import { useState } from "react";
import { createFileRoute, Navigate, useNavigate } from "@tanstack/react-router";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/session";

export const Route = createFileRoute("/s/")({ component: Login });

export function Login() {
  const { me } = useAuth();
  const navigate = useNavigate();
  const [siteId, setSiteId] = useState("");

  if (me === undefined) return null;
  if (me?.role === "client" && me.site_id) {
    return <Navigate to="/s/$siteId" params={{ siteId: me.site_id }} replace />;
  }
  if (me?.role === "vendor_admin") return <Navigate to="/admin/overview" replace />;

  return (
    <main className="mx-auto flex min-h-[65vh] max-w-md flex-col justify-center px-5 py-12">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Log in to your site</CardTitle>
          <CardDescription>Enter your site ID to continue.</CardDescription>
        </CardHeader>
        <CardContent>
          <form
            className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              const id = siteId.trim();
              if (id) navigate({ to: "/s/$siteId/login", params: { siteId: id } });
            }}
          >
            <Label htmlFor="site-id">Site ID</Label>
            <Input
              id="site-id"
              value={siteId}
              onChange={(e) => setSiteId(e.target.value)}
              placeholder="Site ID (e.g. VASAVI)"
            />
            <Button type="submit" className="w-full" disabled={!siteId.trim()}>
              Continue
            </Button>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
