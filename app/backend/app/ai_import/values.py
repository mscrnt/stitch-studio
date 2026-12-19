"""Closed import-connection values and exact money. No network or application imports."""
import ipaddress
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import unquote, urlsplit, urlunsplit

PROVIDERS = ('openai', 'anthropic', 'openai_compatible', 'ollama')
MAX_MICRO = 1_000_000_000_000
_MONEY = re.compile(r'(?:0|[1-9]\d{0,6})(?:\.\d{1,6})?')
FIELDS = {'name', 'provider', 'base_url', 'model', 'billing', 'currency', 'input_rate', 'output_rate', 'rate_date', 'output_limit', 'enabled'}
SERVER_FIELDS = {'monthly_limit', 'member_limit', 'job_limit'}


class Invalid(ValueError):
    def __init__(self, field):
        super().__init__(field)
        self.field = field


def text(value, field, maximum, empty=False):
    if not isinstance(value, str) or len(value) > maximum or any(ord(c)<32 or ord(c)==127 for c in value):
        raise Invalid(field)
    value = value.strip()
    if not value and not empty:
        raise Invalid(field)
    return value


def integer(value, field, least, most):
    if type(value) is not int or not least <= value <= most:
        raise Invalid(field)
    return value


def money(value, field, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not _MONEY.fullmatch(value):
        raise Invalid(field)
    try:
        micros = Decimal(value) * 1_000_000
    except InvalidOperation:
        raise Invalid(field) from None
    if micros > MAX_MICRO:
        raise Invalid(field)
    return int(micros)


def amount(micros):
    return None if micros is None else f'{micros//1_000_000}.{micros%1_000_000:06d}'


def currency(value):
    if not isinstance(value, str) or not re.fullmatch('[A-Z]{3}', value):
        raise Invalid('currency')
    return value


def endpoint(value, *, origin_only=False):
    value = text(value, 'base_url', 2048)
    try:
        parts = urlsplit(value)
        if parts.scheme not in ('http', 'https') or not parts.hostname or '@' in parts.netloc or '?' in value or '#' in value or '\\' in value:
            raise Invalid('base_url')
        host = parts.hostname
        try:
            host = ipaddress.ip_address(host).compressed
        except ValueError:
            host = host.encode('idna').decode('ascii').lower()
            if not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in host.split('.')):
                raise Invalid('base_url')
        port = parts.port
        if port is not None and not 1 <= port <= 65535:
            raise Invalid('base_url')
        path = parts.path.rstrip('/')
        if (origin_only and path) or any(piece in ('.','..') for piece in unquote(path).split('/')) or re.search(r'\s', value):
            raise Invalid('base_url')
        authority = f'[{host}]' if ':' in host else host
        if port is not None and port != (443 if parts.scheme=='https' else 80):
            authority += f':{port}'
        return urlunsplit((parts.scheme, authority, path, '', ''))
    except (ValueError, UnicodeError):
        raise Invalid('base_url') from None


def origin(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, '', '', ''))


def connection(data, server=False):
    expected = FIELDS | (SERVER_FIELDS if server else set())
    if not isinstance(data, dict) or set(data)-{'response_mode','thinking'} != expected:
        raise Invalid('connection')
    if data['provider'] not in PROVIDERS or data['billing'] not in ('hosted','local') or type(data['enabled']) is not bool:
        raise Invalid('provider')
    base = endpoint(data['base_url'])
    if data['billing']=='hosted' and not base.startswith('https://'):
        raise Invalid('base_url')
    if (data['provider']=='ollama' and data['billing']!='local') or (data['provider'] in ('openai','anthropic') and data['billing']!='hosted'):
        raise Invalid('billing')
    result = {key:data[key] for key in ('provider','billing','enabled')}
    if 'response_mode' in data:
        if data['response_mode'] not in ('prompt','json_schema','native_tools') or (data['provider']=='anthropic' and data['response_mode']!='prompt') or (data['response_mode']=='native_tools' and data['provider']!='openai_compatible'):
            raise Invalid('response_mode')
        result['response_mode']=data['response_mode']
    if 'thinking' in data:
        if data['thinking'] not in ('default','on','off') or (data['provider']!='openai_compatible' and data['thinking']!='default'):
            raise Invalid('thinking')
        result['thinking']=data['thinking']
    result.update(name=text(data['name'],'name',80), base_url=base, model=text(data['model'],'model',200,empty=not data['enabled']),
                  currency=currency(data['currency']), input_micro=money(data['input_rate'],'input_rate',True),
                  output_micro=money(data['output_rate'],'output_rate',True), output_limit=integer(data['output_limit'],'output_limit',256,32768))
    stamp = data['rate_date']
    if stamp is not None:
        if not isinstance(stamp,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',stamp):
            raise Invalid('rate_date')
        try:
            date.fromisoformat(stamp)
        except ValueError:
            raise Invalid('rate_date') from None
    if (result['input_micro'] is not None or result['output_micro'] is not None) and stamp is None:
        raise Invalid('rate_date')
    if data['billing']=='local' and (result['input_micro'] is not None or result['output_micro'] is not None):
        raise Invalid('billing')
    result['rate_date'] = stamp
    if server:
        result.update(monthly_micro=money(data['monthly_limit'],'monthly_limit'), member_micro=money(data['member_limit'],'member_limit'),
                      job_micro=money(data['job_limit'],'job_limit'))
        if result['job_micro'] > min(result['monthly_micro'],result['member_micro']):
            raise Invalid('job_limit')
    return result


def public(config):
    result = {key:value for key,value in config.items() if key not in ('input_micro','output_micro','monthly_micro','member_micro','job_micro')}
    for stored, shown in (('input_micro','input_rate'),('output_micro','output_rate'),('monthly_micro','monthly_limit'),('member_micro','member_limit'),('job_micro','job_limit')):
        if stored in config:
            result[shown] = amount(config[stored])
    return result


def key_action(data):
    if 'api_key' not in data or data['api_key']=='••••••••':
        return 'keep', None
    value = data['api_key']
    if value is None or value=='':
        return 'clear', None
    if not isinstance(value,str) or not 1<=len(value)<=8192 or value!=value.strip() or any(ord(c)<33 or ord(c)==127 for c in value):
        raise Invalid('api_key')
    return 'replace', value
