export type AuthMode = "signin" | "register";

export type AuthFormValues = {
  mode: AuthMode;
  username: string;
  email: string;
  password: string;
  confirm: string;
};

export function validateAuth(values: AuthFormValues): string | null {
  const cleanUsername = values.username.trim();
  const cleanEmail = values.email.trim();
  if (!cleanUsername) {
    return values.mode === "register" ? "Add your username." : "Add your username or email.";
  }
  if (!values.password) return "Add your password.";

  if (values.mode === "register") {
    if (cleanUsername.length < 3) return "Use at least 3 characters for your username.";
    if (!/^[A-Za-z0-9_.-]+$/.test(cleanUsername)) {
      return "Usernames can use letters, numbers, dots, dashes and underscores.";
    }
    if (!cleanEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      return "Add a valid email address.";
    }
    if (values.password.length < 8) return "Use at least 8 characters for your password.";
    if (values.password.toLowerCase() === cleanUsername.toLowerCase()) {
      return "Your password can't match your username.";
    }
    if (/^\d+$/.test(values.password)) return "Your password can't be only numbers.";
    if (values.password !== values.confirm) return "The passwords don't match yet.";
  }

  return null;
}
