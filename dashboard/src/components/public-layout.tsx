import { Link } from "@tanstack/react-router";
import { buttonVariants } from "@/components/ui/button";
import { useAuth } from "@/lib/session";
import mark from "../../../brand/svg/mark-tile.svg";

export function PublicLayout({ children }: { children: React.ReactNode }) {
  const { me } = useAuth();

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-4 sm:px-8">
          <Link to="/" className="inline-flex items-center gap-2 text-xl font-semibold tracking-tight">
            <img src={mark} alt="" width={36} height={36} />
            Simpl'd
          </Link>
          {me?.role === "client" && me.site_id ? (
            <Link to="/s/$siteId" params={{ siteId: me.site_id }} className={buttonVariants()}>
              Open dashboard
            </Link>
          ) : (
            <Link to={me ? "/admin/overview" : "/s"} className={buttonVariants()}>
              {me ? "Open dashboard" : "Log in"}
            </Link>
          )}
        </div>
      </header>
      {children}
    </div>
  );
}
