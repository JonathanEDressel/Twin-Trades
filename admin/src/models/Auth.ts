export interface MfaStatus {
  required: boolean;
  enrolled: boolean;
  verified: boolean;
  recovery_codes_left: number;
}

/** Shown once while setting up; kept in component state only. */
export interface MfaSetup {
  secret: string;
  otpauth_uri: string;
}

export interface StepUpResult {
  step_up_token: string;
  expires_in: number;
}
