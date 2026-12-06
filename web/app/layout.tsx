import type { Metadata } from "next";
import { IBM_Plex_Sans_Condensed, Source_Serif_4 } from "next/font/google";
import "./globals.css";

const serif = Source_Serif_4({ subsets: ["latin"], variable: "--serif", display: "swap", style: ["normal", "italic"] });
const cond = IBM_Plex_Sans_Condensed({ subsets: ["latin"], weight: ["400", "500", "600", "700"], variable: "--cond", display: "swap" });

export const metadata: Metadata = {
  title: "2026–27 NBA Forecast · The Long Season",
  description: "Every team's chances, from 50,000 simulations of the rest of the NBA season. Updated daily.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${serif.variable} ${cond.variable}`}>
      <body>
        <header className="masthead">
          <a href="/" className="wordmark">The Long Season</a>
          <nav>
            <a href="/">Forecast</a>
            <a href="/methodology/">Methodology</a>
            <a href="/directions/">Design directions</a>
          </nav>
        </header>
        {children}
        <footer className="colophon">
          <p>
            An independent statistical forecast. Game data from ESPN&rsquo;s public scoreboard; ratings and simulations are our own.
            No affiliation with the NBA or FiveThirtyEight. Team marks belong to their owners.
          </p>
        </footer>
      </body>
    </html>
  );
}
