import fs from "node:fs";
import path from "node:path";
import PlayerPage from "@/components/PlayerPage";

type Index = { players: { slug: string; name: string; team_name: string }[] };

function index(): Index {
  const f = path.join(process.cwd(), "public", "data", "players", "index.json");
  return fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, "utf8")) : { players: [] };
}

export function generateStaticParams() {
  return index().players.map((p) => ({ slug: p.slug }));
}

export async function generateMetadata({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const p = index().players.find((x) => x.slug === slug);
  return { title: p ? `${p.name} · ${p.team_name} · The Long Season` : "Player · The Long Season" };
}

export default async function Page({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return <PlayerPage slug={slug} />;
}
