import assert from "node:assert/strict";
import test from "node:test";

import {
  ApiError,
  badGateway,
  badRequest,
  conflict,
  gatewayTimeout,
  notFound,
  serviceUnavailable,
  sendApiError,
} from "../src/apiError.js";

test("creates errors with the expected HTTP semantics", () => {
  assert.deepEqual(
    [
      badRequest("INVALID_INPUT", "Invalid input"),
      notFound("MISSING_ITEM", "Missing item"),
      conflict("DUPLICATE_ITEM", "Duplicate item"),
      badGateway("INVALID_UPSTREAM", "Invalid upstream response"),
      serviceUnavailable("UPSTREAM_OFFLINE", "Upstream offline"),
      gatewayTimeout("UPSTREAM_TIMEOUT", "Upstream timeout"),
    ].map(({ statusCode, code }) => ({ statusCode, code })),
    [
      { statusCode: 400, code: "INVALID_INPUT" },
      { statusCode: 404, code: "MISSING_ITEM" },
      { statusCode: 409, code: "DUPLICATE_ITEM" },
      { statusCode: 502, code: "INVALID_UPSTREAM" },
      { statusCode: 503, code: "UPSTREAM_OFFLINE" },
      { statusCode: 504, code: "UPSTREAM_TIMEOUT" },
    ],
  );
});

test("serializes a known API error consistently", () => {
  const result = captureResponse(
    badRequest("INVALID_INPUT", "Invalid input", { field: "name" }),
  );

  assert.deepEqual(result, {
    statusCode: 400,
    body: {
      status: "failed",
      code: "INVALID_INPUT",
      errorMessage: "Invalid input",
      details: { field: "name" },
    },
  });
});

test("does not expose unexpected internal error details", () => {
  const originalConsoleError = console.error;
  console.error = () => {};

  try {
    const result = captureResponse(new Error("database password leaked"));

    assert.deepEqual(result, {
      statusCode: 500,
      body: {
        status: "failed",
        code: "INTERNAL_SERVER_ERROR",
        errorMessage: "An unexpected server error occurred.",
      },
    });
  } finally {
    console.error = originalConsoleError;
  }
});

test("normalizes malformed JSON errors", () => {
  const parseError = new SyntaxError("Unexpected token");
  parseError.type = "entity.parse.failed";

  const result = captureResponse(parseError);

  assert.deepEqual(result, {
    statusCode: 400,
    body: {
      status: "failed",
      code: "INVALID_JSON",
      errorMessage: "Request body must contain valid JSON.",
    },
  });
});

function captureResponse(error) {
  const result = {};
  const response = {
    status(statusCode) {
      result.statusCode = statusCode;
      return this;
    },
    json(body) {
      result.body = body;
      return this;
    },
  };

  sendApiError(response, error);
  return result;
}
