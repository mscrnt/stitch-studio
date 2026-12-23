import {ApiError} from '../projects/api.ts';
import {duration,fill,type Translate} from '../projects/text.ts';
import {problemOf} from './connection.ts';

/** Words for a failed Ravelry step, saying what to do next. Upstream text is never shown. */
export function errorText(t:Translate,error:unknown):string{
 const code=error instanceof ApiError?error.code:'';
 if(code==='ravelry_rate_limited'){
  const wait=Number((error as ApiError).detail?.retry_after);
  return wait>0?fill(t('ravelryWaitFor'),{time:duration(wait,t)}):t('ravelryWait');
 }
 const key:Record<string,string>={
  ravelry_busy:'ravelryBusy',
  ravelry_credentials_refused:'ravelryCheckKey',
  ravelry_credentials_missing:'ravelryEnterKey',
  ravelry_storage_failed:'ravelryStorageFailed',
  ravelry_settings_changed:'ravelryChanged',
  ravelry_not_connected:'ravelryNotConnected',
  ravelry_reconnect:'ravelryReconnectNeeded',
  ravelry_connection_changed:'ravelryConnectionChanged',
  ravelry_search_invalid:'ravelrySearchInvalid',
  ravelry_settings_invalid:'ravelryCheckSettings',
  invalid_request:'ravelryCheckSettings',
  ravelry_response_invalid:'ravelryResponseInvalid',
 };
 return t(key[code]??'ravelryUnavailable');
}

/** The same for a member's own connection and the operator's setup for it (ST-152). */
export function connectionError(t:Translate,error:unknown):string{
 const {key,wait}=problemOf(error);
 return wait>0?fill(t('ravelryWaitFor'),{time:duration(wait,t)}):t(key);
}
