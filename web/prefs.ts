// Preferences of this device: colours, whether the sidebar is open, and how the library is laid out.
// They are cookies because the desktop app uses a new port at every start, and browser storage is separate for each port.
export type Theme = "light" | "dark" | "system";
export const readPref = (name: string) => new RegExp(`(?:^|; )bh_${name}=(\\w+)`).exec(document.cookie)?.[1];
export const savePref = (name: string, value: string) => { document.cookie = `bh_${name}=${value}; Path=/; Max-Age=31536000; SameSite=Strict`; };

/** Runs before the first paint, so the page never flashes in the wrong colours or width. */
export const BEFORE_PAINT = `(function(){var g=function(n){return(document.cookie.match("(?:^|; )bh_"+n+"=(\\\\w+)")||[])[1]},d=document.documentElement.dataset;d.theme=g("theme")||"light";d.nav=location.pathname.indexOf("/read/")===0?"rail":g("nav")||"open"})()`;
