import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { Skeleton as BoneSkeleton } from "boneyard-js/react";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, SiteGate, SiteHeading, StockCards } from "@/components/site-portal";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { InventorySnapshot } from "@/lib/contract";
import { boneStyle, mockSnapshot, useSiteSnapshot } from "@/lib/site-data";

export const Route = createFileRoute("/s/$siteId/stock")({
  component: SiteStockRoute,
});

function SiteStockRoute() {
  const { siteId } = Route.useParams();
  return <SiteStock siteId={siteId} />;
}

export function SiteStock({ siteId }: { siteId: string }) {
  const [view, setView] = useState<"products" | "materials">("products");
  const state = useSiteSnapshot(siteId);
  if (state.status === "error" || state.status === "unauthenticated" || state.status === "forbidden")
    return <SiteGate state={state} siteId={siteId} title="Cannot open viewer" />;
  if (state.status === "empty")
    return <EmptyState title="No data yet" description={state.message} />;

  const snap = state.status === "ready" && state.data?.site_id === siteId ? state.data : null;
  if (snap && !snap.stock_counts && !snap.inventory)
    return (
      <EmptyState
        title="No stock counts yet"
        description="Raw rolls, packed cartons and dispatches will appear here after the first sync."
      />
    );

  return (
    <div className="flex flex-col gap-6">
      <SiteHeading
        siteId={siteId}
        title="Stock"
        pushedAt={snap?.pushed_at}
        mock={state.status === "ready" && state.mock}
      />
      <div role="group" aria-label="Inventory view" className="flex flex-wrap gap-2">
        <Button variant={view === "products" ? "default" : "outline"}
          aria-pressed={view === "products"} onClick={() => setView("products")}>
          Product Inventory
        </Button>
        <Button variant={view === "materials" ? "default" : "outline"}
          aria-pressed={view === "materials"} onClick={() => setView("materials")}>
          Raw Materials
        </Button>
      </div>
      {view === "products" ? <>
      <BoneSkeleton
        name="site-stock"
        loading={!snap}
        {...boneStyle}
        fixture={<StockCards stock={mockSnapshot(siteId).stock_counts!} />}
        fallback={
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-28" />
            ))}
          </div>
        }
      >
        {snap?.stock_counts ? <StockCards stock={snap.stock_counts} /> : null}
      </BoneSkeleton>
      {snap?.stock_counts && <ProductInventory products={snap.stock_counts.products} />}
      </> : snap?.inventory ? <InventoryTables inventory={snap.inventory} /> : snap ? (
        <EmptyState title="Raw Materials" description="Balances and movement history will appear after the factory syncs inventory." />
      ) : <Skeleton className="h-28" />}
    </div>
  );
}

const quantity = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });
const quantityChange = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3, signDisplay: "exceptZero" });
const movementDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" });

function ProductInventory({ products }: { products?: { name: string; boxes: number; weight_kg: number }[] }) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Ready stock by product</CardTitle></CardHeader>
      <CardContent>
        {products?.length ? (
          <Table aria-label="Ready stock by product">
            <TableHeader><TableRow>
              <TableHead scope="col">Product</TableHead>
              <TableHead scope="col" className="text-right">Ready cartons</TableHead>
              <TableHead scope="col" className="text-right">Net weight (kg)</TableHead>
            </TableRow></TableHeader>
            <TableBody>{products.map((product) => (
              <TableRow key={product.name}>
                <TableCell className="font-medium">{product.name}</TableCell>
                <TableCell className="text-right tabular-nums">{quantity.format(product.boxes)}</TableCell>
                <TableCell className="text-right tabular-nums">{quantity.format(product.weight_kg)}</TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
        ) : <p className="text-sm text-muted-foreground">{products
          ? "No cartons are ready to dispatch."
          : "Product weights will appear after the factory syncs from the updated app."}</p>}
      </CardContent>
    </Card>
  );
}

function InventoryTables({ inventory }: { inventory: InventorySnapshot }) {
  const movements = [...inventory.movements].sort((a, b) => b.id - a.id);
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle id="raw-materials-title" className="text-base">Raw Materials</CardTitle>
        </CardHeader>
        <CardContent>
          <Table aria-labelledby="raw-materials-title">
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Material</TableHead>
                <TableHead scope="col" className="text-right">Current balance</TableHead>
                <TableHead scope="col">Unit</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {inventory.materials.map((material) => (
                <TableRow key={material.id}>
                  <TableCell className="font-medium">{material.name}</TableCell>
                  <TableCell className="text-right tabular-nums">{quantity.format(material.quantity)}</TableCell>
                  <TableCell>{material.unit}</TableCell>
                </TableRow>
              ))}
              {!inventory.materials.length && (
                <TableRow>
                  <TableCell colSpan={3} className="text-muted-foreground">No active raw materials.</TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle id="movement-history-title" className="text-base">Movement History</CardTitle>
        </CardHeader>
        <CardContent>
          <Table aria-labelledby="movement-history-title">
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Date and time</TableHead>
                <TableHead scope="col">Administrator</TableHead>
                <TableHead scope="col">Material</TableHead>
                <TableHead scope="col">Action</TableHead>
                <TableHead scope="col" className="text-right">Change</TableHead>
                <TableHead scope="col" className="text-right">Balance</TableHead>
                <TableHead scope="col">Unit</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {movements.map((movement) => (
                <TableRow key={movement.id}>
                  <TableCell className="whitespace-nowrap">
                    <time dateTime={movement.at}>{movementDate.format(new Date(movement.at))}</time>
                  </TableCell>
                  <TableCell>{movement.actor}</TableCell>
                  <TableCell className="font-medium">{movement.name}</TableCell>
                  <TableCell className="capitalize">{movement.action}</TableCell>
                  <TableCell className="text-right tabular-nums">{quantityChange.format(movement.delta)}</TableCell>
                  <TableCell className="text-right tabular-nums">{quantity.format(movement.balance)}</TableCell>
                  <TableCell>{movement.unit}</TableCell>
                </TableRow>
              ))}
              {!movements.length && (
                <TableRow>
                  <TableCell colSpan={7} className="text-muted-foreground">No material movements yet.</TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </>
  );
}
