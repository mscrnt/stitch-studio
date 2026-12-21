"""Operators configure local providers; members can use the approved server default."""
import ipaddress
import json
from urllib.parse import urlsplit

from app.ai_import import values


def origins(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_policy'").fetchone():
        return []
    row=conn.execute('SELECT local_origins_json FROM ai_import_policy WHERE singleton=1').fetchone()
    return json.loads(row[0]) if row else []


def operator(conn, user_id):
    row=conn.execute('SELECT is_admin FROM users WHERE id=?',(user_id,)).fetchone()
    return bool(row and row[0])


def personal_allowed(conn):
    """Preserve existing personal connections until an operator turns them off."""
    row = conn.execute("SELECT value FROM app_settings WHERE key='import_ai_allow_personal'").fetchone()
    return row is None or row[0] == 'true'


def use_local(conn, user_id, connection):
    """Authority to use a saved local destination, never to choose or edit one."""
    if connection is None:
        return False
    if operator(conn, user_id):
        return True
    if connection['scope'] != 'server':
        return False
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_defaults'").fetchone():
        return False
    row = conn.execute('SELECT connection_id FROM ai_import_defaults WHERE singleton=1').fetchone()
    return bool(row and row[0] == connection['id'])


def local(conn, config):
    """Recognize declared local services and known local destinations without DNS.

    A hosted label does not turn a local address into a public provider. The
    eventual transport must also enforce this rule against its connected peer.
    """
    if config['billing']=='local' or config['provider']=='ollama' or urlsplit(config['base_url']).scheme=='http' or values.origin(config['base_url']) in origins(conn):
        return True
    host=urlsplit(config['base_url']).hostname.rstrip('.').lower()
    try:
        address=ipaddress.ip_address(host)
        return not address.is_global or address.is_multicast
    except ValueError:
        return '.' not in host or host.endswith(('.localhost','.local','.lan','.internal','.home.arpa'))
