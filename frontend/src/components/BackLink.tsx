import Link from "next/link";
import { Icon } from "@/components/Icon";
import { backLabel } from "@/lib/nav";

/** The "back to where you came from" link above a detail page's title. */
export function BackLink({ href, label }: { href: string; label?: string }) {
  return (
    <Link href={href} className="back-link">
      <Icon name="arrowLeft" size={15} />
      {label ?? backLabel(href)}
    </Link>
  );
}
