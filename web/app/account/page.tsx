"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Appearance, Avatar, useMe } from "@/components/Shell";
import { Problem, useApi } from "@/components/ui";
import { api } from "@/lib";

type Mine = { questions: number; searches: number; books: number; collections: number; since: string | null; computer: string; zone: string | null };
type Device = { device: string; started: string; current: boolean };

/** Cuts the middle square out of a picture and shrinks it, so the original never leaves the page. */
async function square(file: File, size = 256) {
  const img = await createImageBitmap(file), side = Math.min(img.width, img.height);
  const c = Object.assign(document.createElement("canvas"), { width: size, height: size }), g = c.getContext("2d")!;
  g.fillStyle = "#fff";
  g.fillRect(0, 0, size, size);
  g.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, size, size);
  return c.toDataURL("image/jpeg", 0.86).split(",")[1];
}

const zoneNames = () => (typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : ["UTC"]);
const date = (iso: string, opts: Intl.DateTimeFormatOptions) => new Date(iso).toLocaleDateString(undefined, opts);

export default function Page() {
  const { me, reload } = useMe();
  const { data: mine, error: mineError, reload: reloadMine } = useApi<Mine>("/account");
  const { data: devices, error: devicesError, reload: reloadDevices } = useApi<{ sessions: Device[] }>(me.password ? "/account/sessions" : null);
  const picker = useRef<HTMLInputElement>(null);
  const [said, setSaid] = useState({ where: "", text: "", bad: false });
  const [picked, setPicked] = useState<string | null>(null); // a time zone chosen in the list, until it is saved
  const [here, setHere] = useState(""); // this computer's time zone, read after the page has loaded
  useEffect(() => setHere(Intl.DateTimeFormat().resolvedOptions().timeZone), []);
  const zone = picked ?? mine?.zone ?? here;
  const run = (where: string, work: Promise<unknown>, text: string) => work.then(() => { setSaid({ where, text, bad: false }); setPicked(null); reload(); reloadMine(); reloadDevices(); return true; }, (e) => { setSaid({ where, text: e.message, bad: true }); return false; });
  const Said = ({ at }: { at: string }) => said.where !== at ? null : said.bad ? <Problem text={said.text} /> : <p className="quiet" role="status">{said.text}</p>;
  const others = devices?.sessions.filter((s) => !s.current).length ?? 0;
  const login = me.user === "local" ? "This computer" : me.user;
  return (
    <div className="narrow settings">
      <header className="profile">
        <Avatar size={96} />
        <div>
          <h1>{me.name}</h1>
          <p className="quiet">{[me.user === "local" ? "On this computer" : me.user, me.location, me.owner ? "Owner of this library" : "Reader"].filter(Boolean).join(" · ")}</p>
          {mine && <ul aria-label="Your history">
            <li><Link href="/recent"><b>{mine.questions.toLocaleString()}</b> {mine.questions === 1 ? "question" : "questions"}</Link></li>
            <li><Link href="/recent"><b>{mine.searches.toLocaleString()}</b> {mine.searches === 1 ? "search" : "searches"}</Link></li>
            <li><Link href="/activity"><b>{mine.books.toLocaleString()}</b> {mine.books === 1 ? "book read" : "books read"}</Link></li>
          </ul>}
        </div>
      </header>

      <section aria-labelledby="profile-title">
        <h2 id="profile-title">Profile</h2>
        <p className="quiet">Your name and picture, as they appear in this library.</p>
        <div className="picture">
          <button onClick={() => picker.current?.click()}>{me.photo ? "Change picture" : "Add a picture"}</button>
          {me.photo && <button onClick={() => run("profile", api("/account/photo", { method: "DELETE" }), "Picture removed.")}>Remove picture</button>}
          <input ref={picker} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void run("profile", square(f).then((jpeg) => api("/account/photo", { method: "PUT", body: { jpeg } }), () => { throw new Error("That picture could not be read."); }), "Picture saved."); }} />
        </div>
        <form className="fields" onSubmit={(e) => { e.preventDefault(); void run("profile", api("/account", { method: "PATCH", body: Object.fromEntries(new FormData(e.currentTarget)) }), "Profile saved."); }}>
          <div className="readonly">
            <span>Login</span>
            <b>{login}</b>
            <small>Bookhound takes it from Tailscale or this computer. It can not be changed here, so your history stays with it.</small>
          </div>
          <label>Name<input name="name" key={me.name} defaultValue={me.name} required maxLength={80} autoComplete="name" /></label>
          <label>Location<input name="location" key={me.location} defaultValue={me.location} maxLength={80} autoComplete="address-level2" placeholder="City, country" /></label>
          <label>Time zone
            <select name="zone" value={zone} disabled={!mine} onChange={(e) => setPicked(e.target.value)}>
              {[...new Set([zone, ...zoneNames()])].filter(Boolean).map((z) => <option key={z} value={z}>{z.replace(/_/g, " ")}</option>)}
            </select>
          </label>
          {mine && here && here !== zone && <p><button type="button" className="link" onClick={() => setPicked(here)}>Use this computer's time zone</button></p>}
          <Said at="profile" />
          <div className="actions"><button className="main">Save</button></div>
        </form>
      </section>

      <section aria-labelledby="library-title">
        <h2 id="library-title">Library</h2>
        <p className="quiet">What you can see here, and where the library is kept.</p>
        {mine ? <dl className="facts">
          <div><dt>Role</dt><dd>{me.owner ? "Owner" : "Reader"} <span className="quiet">{me.owner ? "You look after the folders, uploads and models." : "You search the collections you can see."}</span></dd></div>
          <div><dt>Computer</dt><dd>{mine.computer || "This computer"}</dd></div>
          <div><dt>Collections</dt><dd><Link href="/library">{mine.collections.toLocaleString()} {mine.collections === 1 ? "collection" : "collections"}</Link> you can see</dd></div>
          {mine.since && <div><dt>Member since</dt><dd>{date(mine.since, { month: "long", year: "numeric" })}</dd></div>}
        </dl> : mineError ? <><Problem text="Could not load your library details." /><button onClick={() => reloadMine()}>Try again</button></> : <p className="quiet">Loading your library details.</p>}
      </section>

      <section aria-labelledby="security-title">
        <h2 id="security-title">Security</h2>
        <p className="quiet">How you sign in, your password and the devices that are signed in.</p>
        <dl className="facts">
          <div><dt>Signed in with</dt><dd>{me.user === "local" ? "This computer" : "Tailscale"}</dd></div>
        </dl>
        <h3 className="sub">Password</h3>
        <p>{me.password ? "Bookhound asks for your password on each new device, and again after 30 days or after you sign out." : "No password is set, so Bookhound opens without asking."}</p>
        <p className="quiet">A password keeps other people who use this device out of your library. It does not encrypt the files or the database on the disk. If you forget it, the README explains how to remove it on the computer that runs Bookhound.</p>
        <form className="fields" onSubmit={async (e) => { e.preventDefault(); const f = e.currentTarget, d = new FormData(f); if (d.get("password") !== d.get("again")) return setSaid({ where: "password", text: "The two new passwords are different.", bad: true }); if (await run("password", api("/account/password", { body: { current: d.get("current") ?? undefined, password: d.get("password") } }), "Password saved. Other devices have to sign in again.")) f.reset(); }}>
          <input hidden readOnly autoComplete="username" value={me.user} />
          {me.password && <label>Current password<input name="current" type="password" required autoComplete="current-password" /></label>}
          <label>{me.password ? "New password" : "Password"}, at least 8 characters<input name="password" type="password" minLength={8} maxLength={200} required autoComplete="new-password" /></label>
          <label>The same again<input name="again" type="password" required autoComplete="new-password" /></label>
          <Said at="password" />
          <div className="actions"><button className="main">{me.password ? "Change password" : "Set a password"}</button>
            {me.password && <button type="button" onClick={(e) => { const current = (e.currentTarget.form!.elements.namedItem("current") as HTMLInputElement).value; void run("password", api("/account/password", { body: { current, password: "" } }), "Password removed. Bookhound opens without asking."); }}>Remove password</button>}</div>
        </form>

        <h3 className="sub">Signed-in devices</h3>
        {!me.password && <p className="quiet">Nothing to sign out. Set a password to ask for it on each new device.</p>}
        {me.password && devices && <ul className="devices" aria-label="Signed-in devices">
          {devices.sessions.map((s, i) => <li key={i}>
            <span>{s.device || "Another browser"}{s.current && <b> (this device)</b>}</span>
            <span className="quiet">Signed in {date(s.started, { day: "numeric", month: "short", year: "numeric" })}</span>
          </li>)}
        </ul>}
        {me.password && devicesError && <Problem text="Could not load the devices. Try again." />}
        {me.password && devices && !devices.sessions.length && <p className="quiet">No devices are signed in.</p>}
        <Said at="sessions" />
        {me.password && <div className="actions"><button disabled={!others} onClick={() => void run("sessions", api("/account/sessions", { method: "DELETE" }).then((r) => { if (r.signed_out === 0) throw new Error("No other device was signed in."); }), "Other devices are signed out.")}>Sign out other devices</button></div>}
        <p className="quiet">Sign in with Google: not set up yet.</p>
      </section>

      <section aria-labelledby="preferences-title">
        <h2 id="preferences-title">Preferences</h2>
        <p className="quiet">Colours, and what Bookhound tells you about.</p>
        <Appearance />
        <p><Link href="/account/notifications">Notification settings</Link></p>
      </section>

      <section><h2>About</h2><p><i>Exploro.</i> I search it out.</p><p className="quiet">Bookhound {process.env.VERSION}, open source under the Apache License 2.0.</p></section>
    </div>
  );
}
