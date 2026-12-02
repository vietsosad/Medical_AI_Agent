"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { motion } from "framer-motion";

import { CareJourneyTrack } from "@/components/patient/journey/CareJourneyTrack";
import { journeyProgress, type HomeJourney, type JourneyStation } from "@/lib/care-journey";
import { DURATION, EASE_OUT } from "@/lib/motion";

import type { HeroCopy } from "./home-copy";

interface JourneyHeroProps {
  journey: HomeJourney;
  stations: JourneyStation[];
  copy: HeroCopy;
}

/**
 * Thẻ chính của màn "Hôm nay": người bệnh đang ở trạm nào và việc nên làm
 * tiếp theo. Hai lớp giấy mỏng phía sau gợi rằng đây là một hồ sơ đang dày lên
 * qua từng bước; nét điện tim mờ vẽ chậm trong nền là chuyển động duy nhất của
 * khối, phần chữ và nút luôn nổi lên trên.
 */
export function JourneyHero({ journey, stations, copy }: JourneyHeroProps) {
  return (
    <section aria-labelledby="journey-title" className="relative pb-4">
      <div aria-hidden="true" className="absolute inset-x-8 bottom-0 h-12 rounded-3xl border border-border bg-muted" />
      <div aria-hidden="true" className="absolute inset-x-4 bottom-2 h-12 rounded-3xl border border-border bg-card" />
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: DURATION.gentle, ease: EASE_OUT }}
        className="relative overflow-hidden rounded-3xl border border-border bg-card p-6 shadow-sm sm:p-8"
      >
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 120"
          preserveAspectRatio="none"
          className="ecg-trace pointer-events-none absolute inset-x-0 top-4 h-28 w-full text-brand-edge opacity-70"
        >
          <path
            d="M0 70h300l18-30 24 64 22-80 20 46h220l16-22 22 44 18-52 18 30h260l20-26 26 52 20-38h236"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        <div className="relative flex flex-col gap-8">
          <div className="flex flex-wrap items-end justify-between gap-6">
            <div className="flex max-w-2xl flex-col gap-2">
              <p className="text-sm font-semibold text-brand">Hành trình chăm sóc · Bước {journey.stage}/4</p>
              <h2 id="journey-title" className="text-2xl font-bold leading-tight tracking-tight text-foreground sm:text-3xl">
                {copy.title}
              </h2>
              <p className="text-base leading-7 text-muted-foreground">{copy.body}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                href={copy.primary.href}
                className="inline-flex min-h-12 items-center gap-2 rounded-2xl bg-brand px-6 text-base font-semibold text-brand-foreground shadow-sm transition-colors duration-[180ms] hover:bg-brand-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:ring-offset-2"
              >
                {copy.primary.label}
                <ArrowRight className="size-5" aria-hidden="true" />
              </Link>
              <Link
                href={copy.secondary.href}
                className="inline-flex min-h-12 items-center rounded-2xl border border-border bg-card px-4 text-base font-semibold text-foreground transition-colors duration-[180ms] hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
              >
                {copy.secondary.label}
              </Link>
            </div>
          </div>
          <CareJourneyTrack
            stations={stations}
            progress={journeyProgress(journey.stage, journey.complete)}
            complete={journey.complete}
          />
        </div>
      </motion.div>
    </section>
  );
}
