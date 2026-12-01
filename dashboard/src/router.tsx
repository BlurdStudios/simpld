// The SPA uses this code-based route tree. Route components live in src/routes.
import {
  Link,
  Outlet,
  createRootRoute,
  createRoute,
  createRouter,
  redirect,
  useParams,
} from "@tanstack/react-router";
import { AuthProvider, RequireAdmin, meSession } from "@/lib/session";
import { DashboardShell } from "@/components/shell";
import { Landing } from "./routes/index";
import { Dashboard } from "./routes/admin.overview";
import { Login } from "./routes/s.index";
import { SiteOverview } from "./routes/s.$siteId.index";
import { SiteProduction } from "./routes/s.$siteId.production";
import { SiteOrders } from "./routes/s.$siteId.orders";
import { SiteStock } from "./routes/s.$siteId.stock";
import { SiteLicence } from "./routes/s.$siteId.licence";
import { SiteDownloads } from "./routes/s.$siteId.downloads";
import { SiteLogin, validateSiteLoginSearch } from "./routes/s.$siteId.login";
import { AdminLogin } from "./routes/admin.login";
import { Licence } from "./routes/admin.license";
import { Downloads } from "./routes/admin.downloads";
import { Admin, validateAdminSearch } from "./routes/admin.manage";

const rootRoute = createRootRoute({
  component: () => (
    <AuthProvider>
      <DashboardShell>
        <Outlet />
      </DashboardShell>
    </AuthProvider>
  ),
});

const landingRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: () => {
    return <Landing />;
  },
});

// Customer portal layout — each page below is a real child route.
const siteRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/s/$siteId",
  // Preemptive auth gate (the API 401 handling in site-data stays as the
  // runtime backstop). Site users NEVER see vendor login: an unauthenticated
  // visitor goes straight to THIS site's login, and a client poking another
  // site's URL bounces to their own portal. vendor_admin passes through —
  // the page's 403 card handles what they may not read.
  beforeLoad: async ({ params, location }) => {
    const me = await meSession();
    const siteId = (params as { siteId: string }).siteId;
    if (!me) {
      const next = location.pathname.split("/").filter(Boolean)[2];
      throw redirect({ to: "/s/$siteId/login", params: { siteId }, search: validateSiteLoginSearch({ next }), replace: true });
    }
    if (me.role === "client" && me.site_id && me.site_id !== siteId) {
      throw redirect({ to: "/s/$siteId", params: { siteId: me.site_id } });
    }
  },
  component: () => <Outlet />,
});

const siteIndexRoute = createRoute({
  getParentRoute: () => siteRoute,
  path: "/",
  component: () => {
    const { siteId } = useParams({ from: siteIndexRoute.id });
    return <SiteOverview siteId={siteId} />;
  },
});

const siteProductionRoute = createRoute({
  getParentRoute: () => siteRoute,
  path: "/production",
  component: () => {
    const { siteId } = useParams({ from: siteProductionRoute.id });
    return <SiteProduction siteId={siteId} />;
  },
});

const siteOrdersRoute = createRoute({
  getParentRoute: () => siteRoute,
  path: "/orders",
  component: () => {
    const { siteId } = useParams({ from: siteOrdersRoute.id });
    return <SiteOrders siteId={siteId} />;
  },
});

const siteStockRoute = createRoute({
  getParentRoute: () => siteRoute,
  path: "/stock",
  component: () => {
    const { siteId } = useParams({ from: siteStockRoute.id });
    return <SiteStock siteId={siteId} />;
  },
});

const siteLicenceRoute = createRoute({
  getParentRoute: () => siteRoute,
  path: "/licence",
  component: () => {
    const { siteId } = useParams({ from: siteLicenceRoute.id });
    return <SiteLicence siteId={siteId} />;
  },
});

const siteDownloadsRoute = createRoute({
  getParentRoute: () => siteRoute,
  path: "/downloads",
  component: () => {
    const { siteId } = useParams({ from: siteDownloadsRoute.id });
    return <SiteDownloads siteId={siteId} />;
  },
});

const siteRouteWithChildren = siteRoute.addChildren([
  siteIndexRoute,
  siteProductionRoute,
  siteOrdersRoute,
  siteStockRoute,
  siteLicenceRoute,
  siteDownloadsRoute,
]);

const siteLoginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/s/$siteId/login",
  validateSearch: validateSiteLoginSearch,
  component: SiteLogin,
});

const sitePickerRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/s",
  component: Login,
});

async function requireVendor({ location }: { location: { href: string } }) {
  const me = await meSession();
  if (!me) throw redirect({
    to: "/admin/login",
    search: { redirect: location.href },
    replace: true,
  });
  if (me.role === "client") {
    if (me.site_id) throw redirect({ to: "/s/$siteId", params: { siteId: me.site_id }, replace: true });
    throw redirect({ to: "/s", replace: true });
  }
}

const adminRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin",
  component: () => <Outlet />,
});

const adminIndexRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/",
  validateSearch: validateAdminSearch,
  beforeLoad: ({ search }) => {
    throw redirect({ to: "/admin/manage", search, replace: true });
  },
});

const adminManageRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/manage",
  validateSearch: validateAdminSearch,
  beforeLoad: requireVendor,
  component: () => (
    <RequireAdmin>
      <Admin />
    </RequireAdmin>
  ),
});

const adminOverviewRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/overview",
  beforeLoad: requireVendor,
  component: Dashboard,
});

const adminLicenseRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/license",
  beforeLoad: requireVendor,
  component: () => (
    <RequireAdmin>
      <Licence />
    </RequireAdmin>
  ),
});

const adminDownloadsRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/downloads",
  beforeLoad: requireVendor,
  component: () => (
    <RequireAdmin>
      <Downloads />
    </RequireAdmin>
  ),
});

const adminLoginRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/login",
  validateSearch: (s: Record<string, unknown>): { redirect?: string } => ({
    redirect: typeof s.redirect === "string" ? s.redirect : undefined,
  }),
  // Already-signed-in vendor staff have nothing to do on the login form.
  beforeLoad: async () => {
    const me = await meSession();
    if (me?.role === "vendor_admin") throw redirect({ to: "/admin/manage" });
    if (me?.role === "client" && me.site_id) {
      throw redirect({ to: "/s/$siteId", params: { siteId: me.site_id }, replace: true });
    }
  },
  component: AdminLogin,
});

const adminRouteWithChildren = adminRoute.addChildren([
  adminIndexRoute, adminManageRoute, adminOverviewRoute,
  adminLicenseRoute, adminDownloadsRoute, adminLoginRoute,
]);

function legacyRoute<const TPath extends string>(path: TPath, to: string) {
  return createRoute({
    getParentRoute: () => rootRoute,
    path,
    beforeLoad: () => { throw redirect({ to, replace: true }); },
  });
}

const routeTree = rootRoute.addChildren([
  landingRoute,
  sitePickerRoute,
  siteRouteWithChildren,
  siteLoginRoute,
  adminRouteWithChildren,
  legacyRoute("/login", "/s"),
  legacyRoute("/dashboard", "/admin/overview"),
  legacyRoute("/licence", "/admin/license"),
  legacyRoute("/download", "/admin/downloads"),
]);

export function getRouter() {
  return createRouter({ routeTree });
}

export { Link };
