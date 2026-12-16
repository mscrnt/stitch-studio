/** The rule for new passwords, the same as in app/auth/passwords.py. The server decides; this only says it earlier. */
export const MIN_CHARACTERS = 12;
export const MAX_BYTES = 72;   // what the server's password hash can hold

export type PasswordProblem = 'password_too_short' | 'password_too_long' | 'password_invalid';

export function passwordProblem(password: string): PasswordProblem | null {
  if ([...password].length < MIN_CHARACTERS) return 'password_too_short';
  if (/\p{Cs}/u.test(password)) return 'password_invalid';
  if (new TextEncoder().encode(password).length > MAX_BYTES) return 'password_too_long';
  return /\p{Cc}/u.test(password) ? 'password_invalid' : null;
}
