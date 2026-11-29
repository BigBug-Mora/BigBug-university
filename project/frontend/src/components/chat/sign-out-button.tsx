"use client";

import { endSession } from "@/app/actions";

export function clearPendingChatTurns() {
  try {
    for (let i = sessionStorage.length - 1; i >= 0; i -= 1) {
      const key = sessionStorage.key(i);
      if (key?.startsWith("estateflow:pending-turn:")) {
        sessionStorage.removeItem(key);
      }
    }
  } catch {
    // Ignore storage failures when private mode or tests restrict sessionStorage.
  }
}

export function SignOutButton() {
  return (
    <form action={endSession} onSubmit={() => clearPendingChatTurns()}>
      <button className="button">Sign out</button>
    </form>
  );
}
