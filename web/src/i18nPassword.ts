// Password sign-in strings (decision a61640f5); es and pt-BR in i18nEs.ts and i18nPtBR.ts.

export const passwordEn = {
  "login.username": "Username",
  "login.password": "Password",
  "login.passwordButton": "Sign in with a password",
  "password.title": "Password",
  "password.intro": "Sign in where you have no passkey. That session reads and drafts; signing still asks for your passkey.",
  "password.new": "New password ({min} characters or more)",
  "password.save": "Save password",
  "password.saved": "Password saved.",
  "password.remove": "Remove password",
  "password.removed": "Password removed.",
  "password.needsPasskey": "Sign in with your passkey to change your password.",
};

export type PasswordKey = keyof typeof passwordEn;
