export default function Loading() {
  return (
    <div role="status" className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Loading. If nobody has visited for a while, the free server needs up to a minute to wake up.
      </p>
      <div className="h-32 animate-pulse rounded-xl bg-muted" />
      <div className="h-64 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}
