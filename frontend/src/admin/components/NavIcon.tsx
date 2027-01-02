import type { ReactNode } from 'react';

const sidebarFrame = <rect x="3" y="4" width="18" height="16" rx="3" />;

const paths = {
  add: <path d="M5 12h14M12 5v14" />,
  remove: <path d="M5 12h14" />,
  replace: <path d="M4 8h16l-4-4M20 16H4l4 4" />,
  refresh: (
    <>
      <path d="M19 7.5v5h-5" />
      <path d="M18.7 12.5a6.8 6.8 0 1 0-1.6 4.4" />
    </>
  ),
  models: <><rect x="4" y="4" width="16" height="16" rx="3" /><rect x="9" y="9" width="6" height="6" /><path d="M9 1v3m6-3v3M9 20v3m6-3v3M1 9h3m-3 6h3m16-6h3m-3 6h3" /></>,
  search: (
    <>
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4 4" />
    </>
  ),
  overview: (
    <>
      <path d="M4 10.5 12 4l8 6.5V19a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z" />
      <path d="M9.5 16.5h5" />
    </>
  ),
  review: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="m8.5 12.2 2.4 2.4 4.8-5" />
    </>
  ),
  submissions: (
    <>
      <path d="M4 13.5V18a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4.5" />
      <path d="M4 13.5h4.2l1.6 2h4.4l1.6-2H20" />
      <path d="M12 11.5v-7m-3 3 3-3 3 3" />
    </>
  ),
  comments: (
    <>
      <path d="M5 6.5a2.5 2.5 0 0 1 2.5-2.5h9A2.5 2.5 0 0 1 19 6.5v6a2.5 2.5 0 0 1-2.5 2.5H10l-4.5 3.5V15A2.5 2.5 0 0 1 5 12.5z" />
      <path d="M8.5 9.5h7" />
    </>
  ),
  tags: (
    <>
      <path d="M11.6 4.5H6a1.5 1.5 0 0 0-1.5 1.5v5.6a1.5 1.5 0 0 0 .44 1.06l6.4 6.4a1.5 1.5 0 0 0 2.12 0l5.6-5.6a1.5 1.5 0 0 0 0-2.12l-6.4-6.4a1.5 1.5 0 0 0-1.06-.44Z" />
      <circle cx="8.5" cy="8.5" r="1" />
    </>
  ),
  duplicates: (
    <>
      <rect x="8" y="8" width="11.5" height="11.5" rx="2.2" />
      <path d="M15.5 8V6.2A2.2 2.2 0 0 0 13.3 4H6.2A2.2 2.2 0 0 0 4 6.2v7.1a2.2 2.2 0 0 0 2.2 2.2H8" />
    </>
  ),
  pictures: (
    <>
      <rect x="4" y="4.5" width="16" height="15" rx="2.5" />
      <circle cx="9.2" cy="9.5" r="1.4" />
      <path d="m5.2 17 4.4-4.2a1.2 1.2 0 0 1 1.7 0l2.6 2.5 2.1-2a1.2 1.2 0 0 1 1.7 0L19.8 15.4" />
    </>
  ),
  series: (
    <path d="M3.5 7.5a2 2 0 0 1 2-2h4l1.7 2h7.3a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" />
  ),
  trends: (
    <>
      <path d="m4.5 16.5 4.8-4.8 3.2 3.2 6.8-6.8" />
      <path d="M15 8h4.5v4.5" />
    </>
  ),
  users: (
    <>
      <circle cx="9.5" cy="8.5" r="3" />
      <path d="M4 18.5a5.5 5.5 0 0 1 11 0" />
      <path d="M16 6.2a2.5 2.5 0 0 1 0 4.6M19.8 18.5a4.5 4.5 0 0 0-3.2-4.3" />
    </>
  ),
  activity: (
    <path d="M3.5 12h4l2.2-5.5 4.6 11 2.2-5.5h4" />
  ),
  server: (
    <>
      <rect x="4" y="5" width="16" height="5.5" rx="1.6" />
      <rect x="4" y="13.5" width="16" height="5.5" rx="1.6" />
      <path d="M7.5 7.75h.01M7.5 16.25h.01" />
    </>
  ),
  keys: (
    <>
      <rect x="3.5" y="6" width="17" height="12" rx="2.2" />
      <path d="M7.5 10h.01M10.5 10h.01M13.5 10h.01M16.5 10h.01M8.5 14h7" />
    </>
  ),
  site: (
    <>
      <circle cx="12" cy="12" r="8.2" />
      <path d="M3.8 12h16.4M12 3.8a12.5 12.5 0 0 1 0 16.4M12 3.8a12.5 12.5 0 0 0 0 16.4" />
    </>
  ),
  external: (
    <path d="M8.5 15.5 16 8m-5.5 0H16v5.5" />
  ),
  sidebar: (
    <>
      {sidebarFrame}
      <path d="M8 8v8" />
    </>
  ),
  sidebarCollapsed: (
    <>
      {sidebarFrame}
      <rect x="6.5" y="7" width="5.5" height="10" rx="1" fill="currentColor" stroke="none" />
    </>
  ),
} satisfies Record<string, ReactNode>;

export type NavIconName = keyof typeof paths;

export function NavIcon({ name }: { name: NavIconName }) {
  return (
    <svg
      className="icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      style={{ fill: 'none', stroke: 'currentColor' }}
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}
