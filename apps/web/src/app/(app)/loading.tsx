import { container } from "@/components/page";
import { Loading, Skeleton, cx } from "@/components/ui";

// Shown by Next.js while a signed-in page's code loads, so a click always answers at once.
export default function AppLoading() {
  return (
    <Loading label="Loading page" className={cx(container, "space-y-6 pb-14 pt-10")}>
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-4 w-96 max-w-full" />
      <div className="grid gap-4 pt-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-24 rounded-2xl" />
        ))}
      </div>
      <Skeleton className="h-72 rounded-2xl" />
    </Loading>
  );
}
