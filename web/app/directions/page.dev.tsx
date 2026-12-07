import Directions from "@/components/Directions";

// Dev only (page.dev.tsx): an internal design exploration, not part of the published site.
export const metadata = { title: "Design directions · The Long Season", robots: { index: false, follow: false } };
export default function Page() {
  return <main className="page"><Directions /></main>;
}
