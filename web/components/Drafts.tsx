"use client";
import { useEffect, useState } from "react";
import { useJSON } from "@/lib/data";
import { canvasToBlob, renderStoryCard, type Card, type TeamMeta } from "@/lib/storyCard";

type Post = { style: "news" | "hook" | "question"; text: string; source: "claude" | "template" };
type Story = { id: string; kind: string; score: number; teams: string[]; angle: string; facts: Record<string, string>;
  card: Card; timing: "morning" | "pregame"; alt: string; posts: Post[]; reply: string };
type Doc = { as_of: string; today: string; generated_at: string; site_url: string; teams: Record<string, TeamMeta>;
  writer: { model: string | null; error: string | null; rejected: Record<string, { style: string; text: string; why: string }[]> };
  stories: Story[] };

const KIND: Record<string, string> = { race: "Title race", mover: "Biggest mover", threshold: "Crossed 50%", upset: "Upset",
  game: "Game that matters tonight", since_opening: "Since opening night", mvp: "MVP race" };
const STYLE: Record<string, string> = { news: "Straight", hook: "Hook", question: "Question (drives replies)" };

/** Unlisted page (noindex): today's post drafts with their cards, ready to copy or open in X. */
export default function Drafts() {
  const { data: doc, error } = useJSON<Doc>("social/latest.json");
  if (error) return <main className="page"><p className="note">No drafts yet. They appear after the next forecast update.</p></main>;
  if (!doc) return <main className="page"><p className="note">Loading…</p></main>;
  const rejected = Object.values(doc.writer.rejected).reduce((n, v) => n + v.length, 0);
  return (
    <main className="page drafts">
      <h1 className="hed">Post drafts</h1>
      <p className="dek">Today&rsquo;s most newsworthy forecast stories, ranked. Each has a card sized for the X feed and
        three wordings; post the link as a reply, not in the post.</p>
      <p className="meta">
        Forecast as of <b>{doc.as_of}</b> · written {new Date(doc.generated_at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
        {" "}· wording: {doc.writer.model ? <>Claude ({doc.writer.model}), checked against the data</> : <>templates{doc.writer.error ? ` (AI unavailable: ${doc.writer.error.slice(0, 120)})` : ""}</>}
        {rejected > 0 && <> · {rejected} draft{rejected > 1 ? "s" : ""} rejected by the fact check</>}
      </p>
      {doc.stories.map((s, i) => <StoryBlock key={s.id} s={s} rank={i + 1} doc={doc} />)}
    </main>
  );
}

function StoryBlock({ s, rank, doc }: { s: Story; rank: number; doc: Doc }) {
  const [img, setImg] = useState<string | null>(null);
  const [blob, setBlob] = useState<Blob | null>(null);
  useEffect(() => {
    let live = true;
    renderStoryCard(s.card, doc.teams, doc.site_url, doc.today).then(async (c) => {
      const b = await canvasToBlob(c);
      if (live) { setBlob(b); setImg(URL.createObjectURL(b)); }
    });
    return () => { live = false; };
  }, [s, doc]);
  return (
    <section className="draft" id={s.id}>
      <div className="draft-head">
        <span className="label">{rank}. {KIND[s.kind] ?? s.kind}</span>
        <span className="note">{s.timing === "pregame" ? "Post before tip-off" : "Post in the morning"} · newsworthiness {s.score.toFixed(2)}</span>
      </div>
      <p className="draft-angle">{s.angle}</p>
      <div className="draft-grid">
        <div>
          {img ? <img src={img} alt={s.alt} className="draft-card" /> : <div className="draft-card ph">Rendering card…</div>}
          <div className="draft-actions">
            <CopyButton label="Copy image" getData={async () => blob!} />
            <CopyButton label="Copy alt text" text={s.alt} />
          </div>
        </div>
        <div>
          {s.posts.map((p) => (
            <div className="draft-post" key={p.style + p.text}>
              <div className="note">{STYLE[p.style]}{p.source === "template" ? " · template" : ""} · {p.text.length}/280</div>
              <p>{p.text}</p>
              <div className="draft-actions">
                <CopyButton label="Copy text" text={p.text} />
                <a className="share-btn" href={`https://x.com/intent/post?text=${encodeURIComponent(p.text)}`} target="_blank" rel="noreferrer">Open in X</a>
              </div>
            </div>
          ))}
          <div className="draft-post reply">
            <div className="note">Reply to your own post with the link</div>
            <p>{s.reply}</p>
            <div className="draft-actions"><CopyButton label="Copy reply" text={s.reply} /></div>
          </div>
        </div>
      </div>
    </section>
  );
}

function CopyButton({ label, text, getData }: { label: string; text?: string; getData?: () => Promise<Blob> }) {
  const [done, setDone] = useState<string | null>(null);
  const go = async () => {
    try {
      if (getData) await navigator.clipboard.write([new ClipboardItem({ "image/png": getData() })]);
      else await navigator.clipboard.writeText(text ?? "");
      setDone("Copied");
    } catch { setDone("Copy failed"); }
    setTimeout(() => setDone(null), 1800);
  };
  return <button className="share-btn" onClick={go}>{done ?? label}</button>;
}
