import dark from "./badge-dark.png";
import light from "./badge-light.png";

// One set of line icons, drawn on a 24 grid with the same stroke, so nothing in the interface looks borrowed.
const PATHS = {
  search: "M5 11a6.5 6.5 0 1 0 13 0 6.5 6.5 0 1 0-13 0M16 15.7 20.5 20.2",
  globe: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 1 0 0-17zM3.5 12h17M12 3.5c2.4 2.5 3.6 5.3 3.6 8.5S14.4 18 12 20.5M12 3.5C9.6 6 8.4 8.8 8.4 12s1.2 6.5 3.6 8.5",
  library: "M5.5 4.5h3v15h-3zM10.5 4.5h3v15h-3zM16 5.4l2.9-.8 3.6 14.1-2.9.8z",
  paper: "M7 3.5h7l4.5 4.5v12.5h-11.5zM13.5 3.5v5h5M10 13h5.5M10 16.5h5.5",
  notes: "M4.5 19.5l1-4 10.7-10.7a2 2 0 0 1 2.9 2.9L8.5 18.5zM14.5 6.5l3 3",
  add: "M12 15.5v-11M8 8.2l4-4 4 4M4.5 14.5v3a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-3",
  quality: "M4.5 19.5h15M7 16v-4.5M12 16V5.5M17 16V9",
  usage: "M4.5 7a7.5 3 0 1 0 15 0 7.5 3 0 1 0-15 0M4.5 7v5c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3V7M4.5 12v5c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-5",
  flow: "M3.5 5h6v5h-6zM14.5 5h6v5h-6zM14.5 15h6v5h-6zM9.5 7.5h5M17.5 10v5",
  plus: "M12 5v14M5 12h14",
  notebook: "M6.5 3.5h10a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2h-10zM9.5 3.5v17M12.5 8h3M4.5 7.5h2M4.5 12h2M4.5 16.5h2",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  recent: "M3.5 12a8.5 8.5 0 1 0 17 0 8.5 8.5 0 1 0-17 0M12 7.5V12l3 2",
  filter: "M4 6.5h16M7 12h10M10 17.5h4",
  panel: "M5.5 4.5h13a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2zM9 4.5v15",
  menu: "M4 7h16M4 12h16M4 17h16",
  pin: "M9 4h6l-.7 6 3.2 3.5h-11l3.2-3.5zM12 13.5V20.5",
  close: "M6.5 6.5l11 11M17.5 6.5l-11 11",
  settings: "M10.2 5.6L10.5 3.2L13.5 3.2L13.8 5.6L15.3 6.3L17.1 4.7L19.3 6.9L17.7 8.7L18.4 10.2L20.8 10.5L20.8 13.5L18.4 13.8L17.7 15.3L19.3 17.1L17.1 19.3L15.3 17.7L13.8 18.4L13.5 20.8L10.5 20.8L10.2 18.4L8.7 17.7L6.9 19.3L4.7 17.1L6.3 15.3L5.6 13.8L3.2 13.5L3.2 10.5L5.6 10.2L6.3 8.7L4.7 6.9L6.9 4.7L8.7 6.3zM9.2 12a2.8 2.8 0 1 0 5.6 0 2.8 2.8 0 1 0-5.6 0",
  out: "M10 4.5H6.5a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2H10M14.5 8l4 4-4 4M18.5 12H9.5",
  next: "M9.5 5.5l6.5 6.5-6.5 6.5",
  back: "M14.5 5.5L8 12l6.5 6.5",
  want: "M3.5 12a8.5 8.5 0 1 0 17 0 8.5 8.5 0 1 0-17 0M8 12h8M12.8 8.8L16 12l-3.2 3.2",
  done: "M3.5 12a8.5 8.5 0 1 0 17 0 8.5 8.5 0 1 0-17 0M8.2 12.3l2.6 2.6 5-5.4",
  book: "M12 6.5c-2-1.6-5-2-8-1.5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.5-6-.1-8 1.5zM12 6.5v13",
  page: "M7 3.5h7l4.5 4.5v12.5h-11.5zM13.5 3.5v5h5M10 17v-4h1.3a1.2 1.2 0 0 1 0 2.4H10",
  cards: "M4.5 4.5h6v6h-6zM13.5 4.5h6v6h-6zM4.5 13.5h6v6h-6zM13.5 13.5h6v6h-6z",
  rows: "M4.5 5.5h3v3h-3zM4.5 15.5h3v3h-3zM10.5 7h9M10.5 17h9",
  list: "M4.5 6h15M4.5 10h15M4.5 14h15M4.5 18h9",
  check: "M5 12.5l4.5 4.5L19 7.5",
  up: "M4 12a8 8 0 1 0 16 0a8 8 0 1 0-16 0M8.3 12.3l2.6 2.6 4.8-5.4",
  down: "M4 12a8 8 0 1 0 16 0a8 8 0 1 0-16 0M9 9l6 6M15 9l-6 6",
  again: "M19 12a7 7 0 1 1-2.2-5.1M19.5 3.8v4.4h-4.4",
  info: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 1 0 0-17zM12 11v5.5M12 7.6v.2",
  braces: "M9 4.5c-2.6 0-2.6 1.6-2.6 3.6S6.4 11 4.5 12c1.9 1 1.9 1.9 1.9 3.9S6.4 19.5 9 19.5M15 4.5c2.6 0 2.6 1.6 2.6 3.6s0 2.9 1.9 3.9c-1.9 1-1.9 1.9-1.9 3.9s0 3.6-2.6 3.6",
  spark: "M10.5 4.5l1.9 5.1 5.1 1.9-5.1 1.9-1.9 5.1-1.9-5.1-5.1-1.9 5.1-1.9zM18 15.5v4.5M15.8 17.8h4.5",
  gear: "M6.5 12a5.5 5.5 0 1 0 11 0a5.5 5.5 0 1 0-11 0M10 12a2 2 0 1 0 4 0a2 2 0 1 0-4 0M12 3.5v3M12 17.5v3M3.5 12h3M17.5 12h3M6 6l2.1 2.1M15.9 15.9L18 18M18 6l-2.1 2.1M8.1 15.9L6 18",
  chip: "M7 7h10v10h-10zM10.2 10.2h3.6v3.6h-3.6zM10 3.8v3.2M14 3.8v3.2M10 17v3.2M14 17v3.2M3.8 10h3.2M3.8 14h3.2M17 10h3.2M17 14h3.2",
  stream: "M4 7.5c2.7-2.4 5.3-2.4 8 0s5.3 2.4 8 0M4 12.5c2.7-2.4 5.3-2.4 8 0s5.3 2.4 8 0M4 17.5c2.7-2.4 5.3-2.4 8 0s5.3 2.4 8 0",
  plug: "M9 3.5v4.5M15 3.5v4.5M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0zM12 17v3.5",
  database: "M5 6.5c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3zM5 6.5v11c0 1.7 3.1 3 7 3s7-1.3 7-3v-11M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3",
  container: "M12 3.5l7.5 4v9l-7.5 4-7.5-4v-9zM4.5 7.5l7.5 4 7.5-4M12 11.5v9",
  trace: "M4 5h9v3.5h-9zM8 10.3h9v3.5h-9zM12 15.6h8v3.5h-8z",
  services: "M4.5 5h15v5h-15zM4.5 14h15v5h-15zM8 7.5h.01M8 16.5h.01",
  alert: "M12 4l9 16H3zM12 10v4.5M12 17.5h.01",
  pause: "M8.5 5.5v13M15.5 5.5v13",
  export: "M12 4v11M8 11l4 4 4-4M4.5 15.5v2a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-2",
  copy: "M9 9h10.5v10.5H9zM15 9V4.5H4.5V15H9",
  send: "M12 19V5.5M6 11.5l6-6 6 6",
  stop: "M7.5 7.5h9v9h-9z",
  follow: "M6 4.5v6.5a2.5 2.5 0 0 0 2.5 2.5H18M14.2 9.7l3.8 3.8-3.8 3.8",
  good: "M4.5 10.5h3.2v9H4.5zM7.7 10.8l3.9-7c1.6.1 2.5 1.2 2.2 2.8l-.6 3.4h4.6a1.8 1.8 0 0 1 1.8 2.2l-1.3 5.7a2 2 0 0 1-2 1.6H7.7",
  bad: "M19.5 13.5h-3.2v-9h3.2zM16.3 13.2l-3.9 7c-1.6-.1-2.5-1.2-2.2-2.8l.6-3.4H6.2a1.8 1.8 0 0 1-1.8-2.2l1.3-5.7a2 2 0 0 1 2-1.6h8.6",
  bell: "M6 16.5v-5.5a6 6 0 0 1 12 0v5.5l1.5 2h-15zM10 20.5a2 2 0 0 0 4 0",
};
export type IconName = keyof typeof PATHS;

export const Icon = ({ name }: { name: IconName }) => (
  <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={name === "more" ? 3 : 1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[name]} /></svg>
);

/** The badge: a hound reading over an open book, in a ring. There is one for each theme, and globals.css shows the right one. */
export const Logo = ({ size = 32 }: { size?: number }) => (
  <span className="logo" style={{ width: size, height: size }}>
    <img className="on-light" src={light.src} width={size} height={size} alt="" /><img className="on-dark" src={dark.src} width={size} height={size} alt="" />
  </span>
);
