export class ApiError extends Error {
  constructor(statusCode, code, message, details) {
    super(message);
    this.name = "ApiError";
    this.statusCode = statusCode;
    this.code = code;
    this.details = details;
  }
}

export function badRequest(code, message, details) {
  return new ApiError(400, code, message, details);
}

export function notFound(code, message, details) {
  return new ApiError(404, code, message, details);
}

export function conflict(code, message, details) {
  return new ApiError(409, code, message, details);
}

export function badGateway(code, message, details) {
  return new ApiError(502, code, message, details);
}

export function serviceUnavailable(code, message, details) {
  return new ApiError(503, code, message, details);
}

export function gatewayTimeout(code, message, details) {
  return new ApiError(504, code, message, details);
}

export function sendApiError(response, error) {
  const apiError = normalizeError(error);

  if (apiError.statusCode >= 500) {
    console.error(error);
  }

  const body = {
    status: "failed",
    code: apiError.code,
    errorMessage: apiError.message,
  };

  if (apiError.details !== undefined) {
    body.details = apiError.details;
  }

  response.status(apiError.statusCode).json(body);
}

function normalizeError(error) {
  if (error instanceof ApiError) {
    return error;
  }

  if (error?.type === "entity.parse.failed") {
    return badRequest(
      "INVALID_JSON",
      "Request body must contain valid JSON.",
    );
  }

  return new ApiError(
    500,
    "INTERNAL_SERVER_ERROR",
    "An unexpected server error occurred.",
  );
}
