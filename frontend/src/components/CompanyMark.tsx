import type { ReactNode } from 'react'

const marks: Record<string, ReactNode> = {
  COP: (
    <>
      <path fill="#e71d35" d="M2 12Q22 9 28 3l-5 8L6 14Z" />
      <text x="2" y="23" fontSize="13" fontWeight="850">
        COP
      </text>
    </>
  ),
  CVX: (
    <>
      <path fill="#0472c6" d="M3 6 16 2l13 4v9l-13-4-13 4Z" />
      <path fill="#ed2036" d="M3 17 16 13l13 4v9l-13 4-13-4Z" />
    </>
  ),
  DIS: (
    <>
      <circle cx="16" cy="16" r="16" fill="#132664" />
      <text x="6" y="24" fontFamily="Georgia,serif" fontStyle="italic" fontSize="23" fill="white">
        D
      </text>
      <path d="M4 11Q16 0 28 11" fill="none" stroke="#65dbee" />
    </>
  ),
  DUK: (
    <>
      <path d="M5 28V13Q7 1 24 2L13 10Z" fill="#12a0ce" />
      <path d="M7 29Q24 29 27 15V4L17 16Z" fill="#78bb39" />
      <path d="M6 26Q7 11 26 3Q25 15 6 26" fill="#00647c" />
    </>
  ),
  GM: (
    <>
      <rect x="2" y="2" width="28" height="28" rx="6" fill="none" stroke="#057cc6" strokeWidth="2.5" />
      <text x="4" y="20" fontSize="15" fontWeight="700" fill="#057cc6" letterSpacing="-1">
        gm
      </text>
      <path d="M15 24h12" stroke="#057cc6" strokeWidth="2" />
    </>
  ),
  NEE: (
    <>
      <circle cx="16" cy="16" r="13" stroke="#00a4d1" strokeWidth="2" fill="none" />
      <path d="M0 19Q18 20 32 5Q24 20 0 22Z" fill="#72b635" />
      <path d="M2 25Q23 22 31 11Q24 26 2 25" fill="#009dd9" />
    </>
  ),
  SO: (
    <>
      <path fill="#137fc3" d="M16 1 1 28l15-5Z" />
      <path fill="#6fbe45" d="M17 1v22l14 5Z" />
      <path fill="#e93137" d="m2 29 14-5 15 5Z" />
    </>
  ),
  XOM: (
    <text x="0" y="23" fontSize="19" fontWeight="900" fill="#ed1930" letterSpacing="-3">
      E<tspan fontSize="16">XX</tspan>
    </text>
  ),
}

export function CompanyMark({ ticker }: { ticker: string }) {
  return (
    <span className="company-mark" aria-hidden="true">
      {marks[ticker] ? <svg viewBox="0 0 32 32">{marks[ticker]}</svg> : ticker.slice(0, 2)}
    </span>
  )
}
