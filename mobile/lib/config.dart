class AppConfig {
  static const String apiBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://127.0.0.1:8000',
  );

  static const String disclaimer =
      'AI-generated estimates are preliminary and are not certified engineering '
      'assessments. Authoritative figures come from deterministic BuildWise services.';

  static const Map<String, String> recoveryMessages = {
    'INVALID_CREDENTIALS': 'Your API key was rejected. An administrator can update it in settings.',
    'MANAGED_QUOTA_EXHAUSTED': 'BuildWise credits are exhausted. Your own API key is never used automatically.',
    'RATE_LIMIT_EXCEEDED': 'Too many requests right now. Please wait a moment and retry.',
    'MODEL_UNHEALTHY': 'This AI model is temporarily unavailable. Deterministic estimates still work.',
    'PROVIDER_UNAVAILABLE': 'The AI provider is temporarily down. Saved estimates and calculations still work.',
    'PROVIDER_TIMEOUT': 'The AI provider took too long. Please try again.',
    'CONFIRMATION_REQUIRED': 'Please review and confirm the change before it is applied.',
    'NETWORK_FAILURE': 'Cannot reach BuildWise. Check your internet connection.',
    'AUTHENTICATION_FAILED': 'Sign-in failed. Check your email and password.',
  };
}
