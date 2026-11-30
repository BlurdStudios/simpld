import { useState, type FormEvent, type RefObject } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export function ChangePasswordDialog({ dialogRef }: { dialogRef: RefObject<HTMLDialogElement> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const newPassword = fields.get("new_password");
    setError("");
    if (newPassword !== fields.get("confirm_password")) {
      setError("The new passwords do not match.");
      return;
    }

    setBusy(true);
    try {
      const response = await fetch("/api/auth/password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: fields.get("current_password"),
          new_password: newPassword,
        }),
      });
      if (!response.ok) {
        const result = await response.json().catch(() => null);
        setError(result?.error ?? "Could not change your password. Try again.");
        return;
      }
      form.reset();
      setSaved(true);
    } catch {
      setError("Could not change your password. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="change-password-title"
      className="m-auto w-[calc(100%-2rem)] max-w-sm rounded-lg border bg-card p-6 text-card-foreground shadow-lg backdrop:bg-black/50"
      onCancel={(event) => { if (busy) event.preventDefault(); }}
      onClose={() => {
        dialogRef.current?.querySelector("form")?.reset();
        setError("");
        setSaved(false);
      }}
    >
      <h2 id="change-password-title" className="mb-4 text-lg font-semibold">Change password</h2>
      {saved ? (
        <div className="grid gap-4">
          <p role="status" className="text-sm">Password changed.</p>
          <Button type="button" autoFocus onClick={() => dialogRef.current?.close()}>Done</Button>
        </div>
      ) : (
        <form onSubmit={submit} className="grid gap-4">
          <div className="grid gap-2">
            <Label htmlFor="change-current-password">Current password</Label>
            <Input id="change-current-password" name="current_password" type="password" autoComplete="current-password" required />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="change-new-password">New password</Label>
            <Input id="change-new-password" name="new_password" type="password" autoComplete="new-password" minLength={8} required />
            <p className="text-xs text-muted-foreground">Use at least 8 characters.</p>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="change-confirm-password">Confirm new password</Label>
            <Input id="change-confirm-password" name="confirm_password" type="password" autoComplete="new-password" minLength={8} required />
          </div>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" disabled={busy} onClick={() => dialogRef.current?.close()}>Cancel</Button>
            <Button disabled={busy}>{busy ? "Saving…" : "Save password"}</Button>
          </div>
        </form>
      )}
    </dialog>
  );
}
