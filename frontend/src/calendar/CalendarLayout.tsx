import type { ReactNode } from "react";

export default function CalendarLayout({ children }: { children: ReactNode }) {
  return (
    <section
      className="flex min-h-[calc(100dvh-64px)] flex-col bg-white p-[clamp(18px,3.2vw,46px)] text-[#111] [--color-accent:#f4f8f6] [--color-accent-foreground:#111] [--color-border:var(--color-calendar-border)] [--color-ring:var(--color-primary)] max-[600px]:min-h-[calc(100dvh-58px)] max-[600px]:px-2.5"
      aria-labelledby="calendar-heading"
    >
      <header className="mx-auto mb-[23px] w-full max-w-[1340px]">
        <h1
          id="calendar-heading"
          className="m-0 mb-1.5 text-[clamp(1.4rem,3vw,1.95rem)] font-[750] tracking-[-0.04em] text-[#080808]"
        >
          학과 일정
        </h1>
        <p className="m-0 text-[0.9rem] leading-[1.6] text-[#414141] break-keep">
          학사일정과 학과 행사를 한눈에 보고, 놓치기 쉬운 마감도 챙겨보세요.
        </p>
      </header>
      <div className="relative flex-1">{children}</div>
    </section>
  );
}
