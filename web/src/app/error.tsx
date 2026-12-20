"use client";

import { Button } from "@/components/ui/button";

export default function ErrorPage() {
  return (
    <div role="alert" className="max-w-lg space-y-3 rounded-xl border bg-white p-6">
      <h1 className="text-lg font-medium">The data couldn&apos;t be loaded</h1>
      <p className="text-sm text-muted-foreground">
        The server may still be waking up. Wait a few seconds and try again.
      </p>
      <Button onClick={() => window.location.reload()}>Try again</Button>
    </div>
  );
}
