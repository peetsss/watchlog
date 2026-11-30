import { ApiError } from "./api";

export function authMessage(error: unknown): string {
  if (error instanceof ApiError) {
    switch (error.code) {
      case "invalid_credentials":
        return "That login and password don't match.";
      case "username_taken":
        return "That username is taken. Try another.";
      case "username_not_allowed":
        return "That username isn't allowed. Pick another one.";
      case "email_taken":
        return "That email is already in use.";
      case "email_unverified":
        return "Verify your email before creating a group.";
      case "invalid_request":
        return "Check the details and try again.";
      case "csrf_failed":
        return "Your session expired. Try again.";
      default:
        return error.message;
    }
  }
  return "Something went wrong. Try again.";
}
