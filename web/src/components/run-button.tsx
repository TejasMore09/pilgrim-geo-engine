"use client";

import { useState, type SubmitEvent } from "react";
import { Button } from "@/components/ui/button";
import { API_URL } from "@/lib/api";

/** Starts the weekly workflow. The token goes straight to the API and is never stored in the browser. */
export function RunButton() {
  const [state, setState] = useState<{ busy: boolean; message: string; failed?: boolean }>({ busy: false, message: "" });

  async function start(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const token = String(new FormData(form).get("token"));
    setState({ busy: true, message: "Starting" });
    try {
      const response = await fetch(`${API_URL}/runs`, { method: "POST", headers: { Authorization: `Bearer ${token}` } });
      const body = await response.json();
      setState({ busy: false, message: response.ok ? body.message : body.error.message, failed: !response.ok });
      if (response.ok) form.reset();
    } catch {
      setState({ busy: false, message: "The server couldn't be reached. Try again in a minute.", failed: true });
    }
  }

  return (
    <form onSubmit={start} className="flex flex-wrap items-end gap-3">
      <label className="text-sm">
        <span className="mb-1 block text-muted-foreground">Admin token</span>
        <input name="token" type="password" required autoComplete="off" className="h-9 w-64 rounded-md border bg-white px-3" />
      </label>
      <Button type="submit" disabled={state.busy}>
        Start a run
      </Button>
      <p role="status" className={`basis-full text-sm ${state.failed ? "text-destructive" : "text-muted-foreground"}`}>
        {state.message}
      </p>
    </form>
  );
}
