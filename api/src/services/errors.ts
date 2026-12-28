// Typed errors for the Services page. The code is stable and the page can act on it. The message is for the reader.
// Anything about the cause (a command, a status code, a path) goes to the log, never to the response.
export type ErrorCode =
  | "unknown_component"
  | "not_restartable"
  | "not_available"
  | "restart_in_progress"
  | "restart_cooldown"
  | "needs_down"
  | "scan_in_progress"
  | "owner_only"
  | "cross_site"
  | "bad_request";

export class ServiceError extends Error {
  code: ErrorCode;
  status: number;
  retryAfter: number | undefined;

  constructor(code: ErrorCode, status: number, message: string, retryAfter?: number) {
    super(message);
    this.name = "ServiceError";
    this.code = code;
    this.status = status;
    this.retryAfter = retryAfter;
  }
}
