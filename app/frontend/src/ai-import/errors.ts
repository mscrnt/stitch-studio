import { ApiError } from '../projects/api.ts';
import { problemText } from '../household/api.ts';
import type { Translate } from '../projects/text.ts';

export function errorText(t:Translate,error:unknown):string {
  if(error instanceof ApiError){
    const key=`importAiError_${error.code}`,translated=t(key);
    if(translated!==key)return translated;
    const friendly:Record<string,string>={ai_consent_gone:'importAiRefreshPreview',ai_consent_changed:'importAiRefreshPreview',
      ai_cost_changed:'importAiFreshCost',ai_import_unavailable:'importAiNotReady',ai_budget_exceeded:'importAiBudgetReached',
      ai_usage_unresolved:'importAiPendingCost',ai_text_missing:'importAiTextMissing',ai_instruction_text_missing:'importAiNoInstructionText',ai_consent_large:'importAiFewerPages',
      ai_attempts_busy:'importAiBusy',ai_connection_disabled:'importAiNeeds_disabled',ai_key_missing:'importAiNeeds_key_missing',
      ai_rates_missing:'importAiNeeds_rates_missing',ai_budget_currency:'importAiNeeds_currency',ai_local_origin:'importAiNeeds_local_origin'};
    Object.assign(friendly,{ai_image_choices:'importAiImageChoices',ai_image_large:'importAiImageLarge',ai_image_source:'importAiImageSource',ai_image_failed:'importAiImageFailed',ai_image_profile:'importAiImageProfile'});
    const message=friendly[error.code];if(message)return t(message);
    if(error.code==='ai_settings_invalid'){
      const field=String(error.detail.field??''),label=t(`importAiField_${field}`);
      return t('importAiInvalid')+(label===`importAiField_${field}`?'':`: ${label}`);
    }
  }
  return problemText(t,error);
}
