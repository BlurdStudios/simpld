import { createFileRoute } from "@tanstack/react-router";
import { HugeiconsIcon } from "@hugeicons/react";
import { BoxesIcon, DeliveryTruck01Icon, PackageIcon } from "@hugeicons/core-free-icons";

export const Route = createFileRoute("/")({ component: Landing });

const features = [
  { title: "Production", detail: "Review output for today and yesterday.", icon: BoxesIcon },
  { title: "Orders", detail: "See order progress and dispatch status.", icon: DeliveryTruck01Icon },
  { title: "Stock", detail: "Check the latest inventory snapshot from your site.", icon: PackageIcon },
];

export function Landing() {
  return (
    <main className="mx-auto max-w-6xl px-5 pb-12 sm:px-8">
      <section className="max-w-3xl py-16 sm:py-24" aria-labelledby="landing-title">
        <h1 id="landing-title" className="text-4xl font-bold tracking-tight sm:text-6xl">
          Factory operations in one place
        </h1>
        <p className="mt-5 max-w-xl text-lg leading-relaxed text-muted-foreground">
          Use the Simpl'd portal to review production, track orders through dispatch, and see what’s in stock at your site.
        </p>
      </section>
      <ul className="grid gap-6 border-t pt-8 sm:grid-cols-3">
        {features.map(({ title, detail, icon }) => (
          <li key={title} className="flex items-start gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-accent text-accent-foreground">
              <HugeiconsIcon icon={icon} size={20} aria-hidden="true" />
            </span>
            <div>
              <h2 className="font-semibold">{title}</h2>
              <p className="mt-1 text-sm text-muted-foreground">{detail}</p>
            </div>
          </li>
        ))}
      </ul>
    </main>
  );
}
