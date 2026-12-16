/** Two fields for a new password, and what is still wrong with it. Setup, reset and change use the same ones. */
import { useId, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { passwordProblem } from './password.ts';

/** `problem` is a translation key, or '' when the password can be sent. */
export function useNewPassword() {
  const [first, setFirst] = useState('');
  const [second, setSecond] = useState('');
  const wrong = passwordProblem(first);
  const problem = wrong ? `household_${wrong}` : first !== second ? 'passwordMismatch' : '';
  return { first, second, setFirst, setSecond, problem, clear: () => { setFirst(''); setSecond(''); } };
}

export default function NewPassword({ value, disabled, fieldClass, inputClass }: {
  value: ReturnType<typeof useNewPassword>; disabled?: boolean; fieldClass: string; inputClass?: string;
}) {
  const { t } = useApp();
  const id = useId();
  return <>
    <div className={fieldClass}>
      <label className="form-label" htmlFor={`${id}-1`}>{t('newPassword')}</label>
      <input id={`${id}-1`} className={inputClass} type="password" autoComplete="new-password" value={value.first} disabled={disabled}
        aria-describedby={`${id}-rule`} onChange={event => value.setFirst(event.target.value)} />
      <small id={`${id}-rule`} className="password-rule">{t('passwordRule')}</small>
    </div>
    <div className={fieldClass}>
      <label className="form-label" htmlFor={`${id}-2`}>{t('confirmNewPassword')}</label>
      <input id={`${id}-2`} className={inputClass} type="password" autoComplete="new-password" value={value.second} disabled={disabled}
        onChange={event => value.setSecond(event.target.value)} />
    </div>
  </>;
}
