import { Outlet, createFileRoute } from "@tanstack/react-router";

// Vendor pages render through this layout.
export const Route = createFileRoute("/admin")({
  component: () => <Outlet />,
});
