export type ApiErrorCode =
  | 'INVALID_URL'
  | 'UNAUTHORIZED'
  | 'FORBIDDEN'
  | 'NOT_FOUND'
  | 'UNPROCESSABLE'
  | 'RATE_LIMITED'
  | 'SERVER_ERROR'
  | 'DECODING_ERROR'
  | 'NETWORK_ERROR'
  | 'TOKEN_MISSING'
  | 'STEP_UP_REQUIRED'
  | 'STEP_UP_CANCELLED';

/** FastAPI 422s carry a list of {msg}; show the first one in plain words. */
function firstValidationMessage(detail: unknown): string | undefined {
  if (!Array.isArray(detail) || detail.length === 0) return undefined;
  const first = detail[0] as { msg?: unknown };
  if (typeof first?.msg !== 'string') return undefined;
  return first.msg.replace(/^Value error, /, '');
}

export class ApiError extends Error {
  code: ApiErrorCode;
  statusCode?: number;
  detail?: string;
  /** The API's own machine-readable code (e.g. BATCH_EXPIRED), when it sent one. */
  serverCode?: string;
  /** The error body's other fields (e.g. a sign-in step's `step` and `pending`). */
  data?: Record<string, unknown>;

  constructor(code: ApiErrorCode, message: string, statusCode?: number, detail?: string) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.statusCode = statusCode;
    this.detail = detail;
  }

  static fromResponse(status: number, body: unknown): ApiError {
    const error = ApiError.build(status, body);
    const obj = body && typeof body === 'object' ? (body as Record<string, unknown>) : {};
    if (typeof obj.code === 'string') error.serverCode = obj.code;
    error.data = obj;
    return error;
  }

  private static build(status: number, body: unknown): ApiError {
    // The API returns { error, code? }; FastAPI validation errors use { detail }.
    const obj = body && typeof body === 'object' ? (body as Record<string, unknown>) : {};
    const detail =
      typeof obj.error === 'string'
        ? obj.error
        : typeof obj.detail === 'string'
          ? obj.detail
          : firstValidationMessage(obj.detail);

    if (obj.code === 'STEP_UP_REQUIRED') {
      return new ApiError('STEP_UP_REQUIRED', detail ?? "Please confirm it's you.", status, detail);
    }

    switch (status) {
      case 401:
        return new ApiError('UNAUTHORIZED', detail ?? 'Authentication required.', status, detail);
      case 403:
        return new ApiError('FORBIDDEN', detail ?? 'Access denied.', status, detail);
      case 404:
        return new ApiError('NOT_FOUND', detail ?? 'Resource not found.', status, detail);
      case 422:
        return new ApiError('UNPROCESSABLE', detail ?? 'Invalid request data.', status, detail);
      case 429:
        return new ApiError('RATE_LIMITED', 'Too many requests. Please wait and try again.', status, detail);
      default:
        return new ApiError('SERVER_ERROR', detail ?? 'An unexpected error occurred.', status, detail);
    }
  }

  get userMessage(): string {
    return this.detail ?? this.message;
  }
}
