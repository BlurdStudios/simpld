import { createFileRoute, Link, Navigate } from "@tanstack/react-router";
import { HugeiconsIcon } from "@hugeicons/react";
import { ViewIcon, Key01Icon, Download01Icon, Shield01Icon } from "@hugeicons/core-free-icons";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/session";

export const Route = createFileRoute("/admin/overview")({ component: Dashboard });

export function Dashboard() {
  const { me } = useAuth();

  if (me === undefined) return null;
  if (!me) return <Navigate to="/admin/login" replace />;

  const clientSite = me.role === "client" ? me.site_id : null;
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Overview</h1>
        <p className="text-sm text-muted-foreground">
          Signed in as {me.email}
          {clientSite ? ` · site ${clientSite}` : ""}
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {clientSite && (
          <Link to="/s/$siteId" params={{ siteId: clientSite }}>
            <Card className="transition-colors hover:border-primary">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <HugeiconsIcon icon={ViewIcon} size={18} /> My site
                </CardTitle>
                <CardDescription>Yesterday + today production, orders, stock.</CardDescription>
              </CardHeader>
            </Card>
          </Link>
        )}
        <Link to="/admin/license">
          <Card className="transition-colors hover:border-primary">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <HugeiconsIcon icon={Key01Icon} size={18} /> Licence
              </CardTitle>
              <CardDescription>Issue a signed licence for a Machine ID.</CardDescription>
            </CardHeader>
          </Card>
        </Link>
        <Link to="/admin/downloads">
          <Card className="transition-colors hover:border-primary">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <HugeiconsIcon icon={Download01Icon} size={18} /> Downloads
              </CardTitle>
              <CardDescription>Latest Simpl'd installer, SHA-256 verified.</CardDescription>
            </CardHeader>
          </Card>
        </Link>
        {me.role === "vendor_admin" && (
          <Link to="/admin/manage">
            <Card className="transition-colors hover:border-primary">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <HugeiconsIcon icon={Shield01Icon} size={18} /> Admin
                </CardTitle>
                <CardDescription>Users, keys, sites, licences, releases.</CardDescription>
              </CardHeader>
            </Card>
          </Link>
        )}
      </div>
    </div>
  );
}
