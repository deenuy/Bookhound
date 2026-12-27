import dark from "./badge-dark.png";
import light from "./badge-light.png";

// One set of line icons, drawn on a 24 grid with the same stroke, so nothing in the interface looks borrowed.
const PATHS = {
  search: "M5 11a6.5 6.5 0 1 0 13 0 6.5 6.5 0 1 0-13 0M16 15.7 20.5 20.2",
  library: "M5.5 4.5h3v15h-3zM10.5 4.5h3v15h-3zM16 5.4l2.9-.8 3.6 14.1-2.9.8z",
  paper: "M7 3.5h7l4.5 4.5v12.5h-11.5zM13.5 3.5v5h5M10 13h5.5M10 16.5h5.5",
  notes: "M4.5 19.5l1-4 10.7-10.7a2 2 0 0 1 2.9 2.9L8.5 18.5zM14.5 6.5l3 3",
  add: "M12 15.5v-11M8 8.2l4-4 4 4M4.5 14.5v3a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-3",
  quality: "M4.5 19.5h15M7 16v-4.5M12 16V5.5M17 16V9",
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
