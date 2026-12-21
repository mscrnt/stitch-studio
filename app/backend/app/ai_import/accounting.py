"""Atomic attempt accounting for the future import worker; no provider or public API.

All writes require the caller's BEGIN IMMEDIATE transaction. Source hashes and
token bounds must be derived server-side from the actual consent payload, never
accepted as a client's claim. A worker must commit begin() before sending, and
must not hold this transaction during a provider call. A returned receipt is not
an instruction to send again. Source consent UI and execution are separate work.
"""
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone

from app.ai_import import policy, values
from app.core import features


class Refused(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def stamp():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def cost(input_tokens, output_tokens, config):
    """Ceiling once, in currency millionths. Rates are per million tokens."""
    return (input_tokens * config['input_micro'] + output_tokens * config['output_micro'] + 999_999) // 1_000_000


def _actor(conn, user_id):
    if not conn.execute("SELECT 1 FROM users WHERE id=? AND disabled_at IS NULL AND admission='active' AND temporary_until IS NULL", (user_id,)).fetchone():
        raise Refused('account_not_active')


def _connection(conn, user_id, connection_id):
    _actor(conn, user_id)
    row = conn.execute('SELECT * FROM ai_import_connections WHERE id=? AND archived_at IS NULL', (connection_id,)).fetchone()
    if row is None or (row['scope']=='personal' and row['owner_id']!=user_id):
        raise Refused('ai_connection_unknown')
    if row['scope']=='personal' and not policy.personal_allowed(conn):
        raise Refused('ai_personal_not_allowed')
    if not row['enabled']:
        raise Refused('ai_connection_disabled')
    config = json.loads(row['config_json'])
    if not config['model']:
        raise Refused('ai_model_missing')
    if policy.local(conn,config):
        if not policy.use_local(conn,user_id,row):
            raise Refused('ai_local_operator_only')
        if values.origin(config['base_url']) not in policy.origins(conn):
            raise Refused('ai_local_origin')
    if config['billing']=='hosted':
        if config['provider']!='openai_compatible' and not conn.execute('SELECT 1 FROM ai_import_keys WHERE connection_id=?', (connection_id,)).fetchone():
            raise Refused('ai_key_missing')
        if config['input_micro'] is None or config['output_micro'] is None or not config['rate_date']:
            raise Refused('ai_rates_missing')
    return row, config


def plan(conn, user_id, connection_id, job_id, source_sha256, payload_sha256, input_bound):
    """Build the reviewable immutable accounting snapshot from current settings.

    No source content or secret is included. The future consent service must bind
    this snapshot to its actual displayed payload and validate ownership itself.
    """
    if not all(isinstance(s, str) and re.fullmatch('[0-9a-f]{64}', s) for s in (source_sha256,payload_sha256)):
        raise Refused('ai_source_invalid')
    if type(input_bound) is not int or not 1 <= input_bound <= 200_000 or not isinstance(job_id,str) or not 1<=len(job_id)<=100:
        raise Refused('ai_request_limit')
    row, config = _connection(conn, user_id, connection_id)
    limits = None
    if config['billing']=='hosted':
        if row['scope']=='personal':
            own = conn.execute('SELECT * FROM ai_import_limits WHERE user_id=?', (user_id,)).fetchone()
            if own is None or own['currency']!=config['currency']:
                raise Refused('ai_budget_currency')
            limits = {k:own[k] for k in ('currency','monthly_micro','job_micro','version')}
        else:
            limits = {k:config[k] for k in ('currency','monthly_micro','member_micro','job_micro')}
    shown = {k:config[k] for k in ('provider','base_url','model','billing','currency','input_micro','output_micro','rate_date','output_limit')}
    if 'response_mode' in config:shown['response_mode']=config['response_mode']
    if 'thinking' in config:shown['thinking']=config['thinking']
    snapshot = {'version':1, 'period':stamp()[:7], 'connection_id':connection_id, 'connection_version':row['version'], 'scope':row['scope'],
                'job_id':job_id, 'source_sha256':source_sha256, 'payload_sha256':payload_sha256,
                'input_bound':input_bound, 'config':shown, 'limits':limits}
    return snapshot, digest([user_id,snapshot])


def _transaction(conn):
    if not conn.in_transaction:
        raise RuntimeError('Attempt writes need a short BEGIN IMMEDIATE transaction')


def _sum(conn, where, args):
    if _has_reconciliation(conn):
        return conn.execute('SELECT COALESCE(SUM(COALESCE(r.amount_micro,exposure_micro)),0) FROM ai_import_attempts '
                            'LEFT JOIN ai_import_reconciliations r ON r.attempt_id=ai_import_attempts.id WHERE '+where,args).fetchone()[0]
    return conn.execute('SELECT COALESCE(SUM(exposure_micro),0) FROM ai_import_attempts WHERE '+where,args).fetchone()[0]


def _has_reconciliation(conn):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_reconciliations'").fetchone())


def _unreconciled(conn):
    return 'NOT EXISTS (SELECT 1 FROM ai_import_reconciliations r WHERE r.attempt_id=ai_import_attempts.id)' if _has_reconciliation(conn) else '1'


def reserve(conn, user_id, operation_id, snapshot, consent_sha256):
    """Reserve once after explicit consent. Caller supplies the server-built plan."""
    _transaction(conn)
    _actor(conn,user_id)
    if not isinstance(operation_id,str) or not 1<=len(operation_id)<=100 or digest([user_id,snapshot])!=consent_sha256:
        raise Refused('ai_consent_changed')
    requested = digest([snapshot['job_id'], consent_sha256])
    old = conn.execute('SELECT * FROM ai_import_attempts WHERE user_id=? AND operation_id=?', (user_id,operation_id)).fetchone()
    if old:
        if old['request_sha256']!=requested:
            raise Refused('operation_reused')
        return dict(old)
    current, expected = plan(conn,user_id,snapshot['connection_id'],snapshot['job_id'],snapshot['source_sha256'],snapshot['payload_sha256'],snapshot['input_bound'])
    if expected!=consent_sha256:
        raise Refused('ai_consent_changed')
    if conn.execute("SELECT COUNT(*) FROM ai_import_attempts WHERE user_id=? AND state IN ('reserved','sending')", (user_id,)).fetchone()[0]>=2:
        raise Refused('ai_attempts_busy')
    if conn.execute("SELECT COUNT(*) FROM ai_import_attempts WHERE state IN ('reserved','sending')").fetchone()[0]>=16:
        raise Refused('ai_attempts_busy')
    cfg, limits, now = current['config'], current['limits'], stamp()
    period, scope = current['period'], current['scope']
    if period!=now[:7]:
        raise Refused('ai_consent_changed')
    reserved = 0 if cfg['billing']=='local' else cost(current['input_bound'],cfg['output_limit'],cfg)
    if cfg['billing']=='hosted':
        where,who = ("scope='personal' AND user_id=?",user_id) if scope=='personal' else ('pool_id=?',current['connection_id'])
        if conn.execute("SELECT 1 FROM ai_import_attempts WHERE "+where+" AND billing='hosted' AND cost_state='unknown' AND exposure_micro=0 AND "+_unreconciled(conn)+' LIMIT 1', (who,)).fetchone():
            raise Refused('ai_usage_unresolved')
        if min(limits['monthly_micro'],limits['job_micro'],limits.get('member_micro',1))<=0:
            raise Refused('ai_budget_exceeded')
        # Currency changes never disguise this month's spending, or a job's old attempts.
        where = "billing='hosted' AND cost_state<>'not_sent' AND user_id=? AND scope=? AND (period=? OR job_id=? OR (cost_state IN ('held','unknown') AND "+_unreconciled(conn)+")) AND currency<>?"
        if conn.execute('SELECT 1 FROM ai_import_attempts WHERE '+where+' LIMIT 1', (user_id,scope,period,current['job_id'],cfg['currency'])).fetchone():
            raise Refused('ai_budget_currency')
        if scope=='personal':
            monthly = _sum(conn,"scope='personal' AND user_id=? AND period=?",(user_id,period))
            job = _sum(conn,"scope='personal' AND user_id=? AND job_id=?",(user_id,current['job_id']))
        else:
            pool = current['connection_id']
            if conn.execute("SELECT 1 FROM ai_import_attempts WHERE pool_id=? AND cost_state<>'not_sent' AND (period=? OR (cost_state IN ('held','unknown') AND "+_unreconciled(conn)+")) AND currency<>? LIMIT 1", (pool,period,cfg['currency'])).fetchone():
                raise Refused('ai_budget_currency')
            monthly = _sum(conn,'pool_id=? AND period=?',(pool,period))
            member = _sum(conn,'pool_id=? AND user_id=? AND period=?',(pool,user_id,period))
            job = _sum(conn,'pool_id=? AND user_id=? AND job_id=?',(pool,user_id,current['job_id']))
            if member+reserved>limits['member_micro']:
                raise Refused('ai_budget_exceeded')
        if monthly+reserved>limits['monthly_micro'] or job+reserved>limits['job_micro']:
            raise Refused('ai_budget_exceeded')
    attempt_id = str(uuid.uuid4())
    conn.execute('INSERT INTO ai_import_attempts (id,user_id,operation_id,job_id,connection_id,pool_id,scope,period,currency,billing,'
                 'request_sha256,consent_sha256,snapshot_json,state,cost_state,reserved_micro,exposure_micro,created_at) '
                 'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                 (attempt_id,user_id,operation_id,current['job_id'],current['connection_id'],current['connection_id'],scope,period,cfg['currency'],cfg['billing'],
                  requested,consent_sha256,encode(current),'reserved','local' if cfg['billing']=='local' else 'held',reserved,reserved,now))
    return dict(conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone())


def _attempt(conn, user_id, attempt_id):
    row = conn.execute('SELECT * FROM ai_import_attempts WHERE id=? AND user_id=?', (attempt_id,user_id)).fetchone()
    if row is None:
        raise Refused('ai_attempt_unknown')
    return row


def cancel(conn, user_id, attempt_id):
    _transaction(conn)
    row = _attempt(conn,user_id,attempt_id)
    if row['state']=='reserved':
        conn.execute("UPDATE ai_import_attempts SET state='cancelled',cost_state='not_sent',exposure_micro=0,estimated_cost_micro=0,finished_at=? WHERE id=?", (stamp(),attempt_id))
    elif row['state']=='sending':
        conn.execute("UPDATE ai_import_attempts SET state='cancelled',cost_state=?,finished_at=? WHERE id=?", ('local' if row['billing']=='local' else 'unknown',stamp(),attempt_id))
    return dict(_attempt(conn,user_id,attempt_id))


def begin(conn, user_id, attempt_id, verify_source):
    """Claim once. Source checker rechecks ownership/consent in this transaction.

    Returns False after releasing a definitely unsent invalid reservation. True
    must be committed before the caller performs its one provider request.
    """
    _transaction(conn)
    row = _attempt(conn,user_id,attempt_id)
    if row['state']!='reserved':
        return False
    saved = json.loads(row['snapshot_json'])
    try:
        _, expected = plan(conn,user_id,saved['connection_id'],saved['job_id'],saved['source_sha256'],saved['payload_sha256'],saved['input_bound'])
        valid = features.ai_enabled(conn) and expected==row['consent_sha256'] and verify_source(conn,saved)
    except Refused:
        valid = False
    if not valid:
        cancel(conn,user_id,attempt_id)
        return False
    conn.execute("UPDATE ai_import_attempts SET state='sending',started_at=? WHERE id=?", (stamp(),attempt_id))
    return True


def _usage(value):
    if value is None:
        return None
    if not isinstance(value,dict) or set(value)!={'input_tokens','output_tokens','unpriced_units'}:
        return None
    if not all(v is None or (type(v) is int and 0<=v<=2_000_000) for v in (value['input_tokens'],value['output_tokens'])):
        return None
    extra = value['unpriced_units']
    if not isinstance(extra,dict) or len(extra)>16 or not all(isinstance(k,str) and re.fullmatch('[a-z_]{1,40}',k) and type(v) is int and 0<=v<=10**12 for k,v in extra.items()):
        return None
    return value


def settle(conn, user_id, attempt_id, outcome, usage):
    """Account for a provider reply, even when a cancellation hid its result.

    This internal call must never be exposed for clients to supply usage. Unknown
    or unpriced usage keeps the reservation; it does not claim a zero bill.
    """
    _transaction(conn)
    row = conn.execute('SELECT * FROM ai_import_attempts WHERE id=?', (attempt_id,)).fetchone()
    if row is None or not (row['user_id']==user_id or (row['user_id'] is None and row['scope']=='server')):
        raise Refused('ai_attempt_unknown')
    if outcome not in ('succeeded','failed'):
        raise Refused('ai_outcome_invalid')
    usage = _usage(usage)
    receipt = digest([outcome,usage])
    if row['settlement_sha256']:
        if row['settlement_sha256']!=receipt:
            raise Refused('ai_attempt_settled')
        return dict(row)
    if row['started_at'] is None or row['state'] not in ('sending','cancelled','unknown'):
        raise Refused('ai_attempt_not_sent')
    cfg = json.loads(row['snapshot_json'])['config']
    known = usage is not None and usage['input_tokens'] is not None and usage['output_tokens'] is not None and not any(usage['unpriced_units'].values())
    estimate = cost(usage['input_tokens'],usage['output_tokens'],cfg) if row['billing']=='hosted' and known else None
    kind = 'local' if row['billing']=='local' else 'estimated' if known else 'unknown'
    exposure = 0 if row['billing']=='local' else estimate if known else row['reserved_micro']
    state = 'cancelled' if row['state']=='cancelled' else outcome
    conn.execute('UPDATE ai_import_attempts SET state=?,cost_state=?,exposure_micro=?,estimated_cost_micro=?,usage_json=?,settlement_sha256=?,finished_at=? WHERE id=?',
                 (state,kind,exposure,estimate,encode(usage) if usage is not None else None,receipt,stamp(),attempt_id))
    return dict(conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone())


def currency_in_use(conn, currency, *, user_id=None, pool_id=None):
    """Settings cannot reset current-period totals or unresolved exposure."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_attempts'").fetchone():
        return False
    where, whom = ('scope=\'personal\' AND user_id=?',user_id) if user_id is not None else ('pool_id=?',pool_id)
    return bool(conn.execute("SELECT 1 FROM ai_import_attempts WHERE "+where+
                             " AND billing='hosted' AND cost_state<>'not_sent' AND currency<>? AND (period=? OR (cost_state IN ('held','unknown') AND "+_unreconciled(conn)+")) LIMIT 1",
                             (whom,currency,stamp()[:7])).fetchone())
