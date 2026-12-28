"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { Appearance, Avatar, useMe } from "@/components/Shell";
import { Problem, useApi } from "@/components/ui";
import { api } from "@/lib";
import css from "./account.module.css";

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

const Card = ({ id, icon, title, about, children }: { id: string; icon?: IconName; title: string; about?: string; children: React.ReactNode }) => (
  <section id={id} className={css.card} aria-labelledby={`${id}-title`}>
    <h2 id={`${id}-title`}>{icon && <Icon name={icon} />}{title}</h2>
    {about && <p className={css.about}>{about}</p>}
    {children}
  </section>
);
const Fact = ({ icon, name, children, action }: { icon: IconName; name: string; children: React.ReactNode; action?: React.ReactNode }) => (
  <div><dt><Icon name={icon} />{name}</dt><dd>{children}</dd>{action && <dd className={css.action}>{action}</dd>}</div>
);
const many = (n: number, one: string, more = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : more}`;

export default function Page() {
  const { me, reload } = useMe();
  const { data: mine, error: mineError, reload: reloadMine } = useApi<Mine>("/account");
  const { data: devices, error: devicesError, reload: reloadDevices } = useApi<{ sessions: Device[] }>(me.password ? "/account/sessions" : null);
  const picker = useRef<HTMLInputElement>(null);
  const [said, setSaid] = useState({ where: "", text: "", bad: false });
  const [picked, setPicked] = useState<string | null>(null); // a time zone chosen in the list, until it is saved
  const [changed, setChanged] = useState(false), [asking, setAsking] = useState(false); // asking: the password form is open
  const [here, setHere] = useState(""); // this computer's time zone, read after the page has loaded
  useEffect(() => setHere(Intl.DateTimeFormat().resolvedOptions().timeZone), []);
  useEffect(() => { if (location.hash) document.querySelector(location.hash)?.scrollIntoView(); }, []);
  const zone = picked ?? mine?.zone ?? here;
  const run = (where: string, work: Promise<unknown>, text: string) => work.then(() => { setSaid({ where, text, bad: false }); setPicked(null); setChanged(false); reload(); reloadMine(); reloadDevices(); return true; }, (e) => { setSaid({ where, text: e.message, bad: true }); return false; });
  const Said = ({ at }: { at: string }) => said.where !== at ? null : said.bad ? <Problem text={said.text} /> : <p className="quiet" role="status">{said.text}</p>;
  const others = devices?.sessions.filter((s) => !s.current).length ?? 0;
  const login = me.user === "local" ? "This computer" : me.user;
  return (
    <div className={css.page}>
      <h1>Account</h1>
      <p className="quiet">Your profile, your library and how you sign in.</p>

      <Card id="profile" title="Profile" about="Your name and picture, as they appear in this library.">
        <div className={css.person}>
          <Avatar size={56} />
          <p><b>{me.name}</b><small>{login}</small></p>
          <div className={css.buttons}>
            <button onClick={() => picker.current?.click()}>{me.photo ? "Change picture" : "Add a picture"}</button>
            {me.photo && <button onClick={() => run("profile", api("/account/photo", { method: "DELETE" }), "Picture removed.")}>Remove</button>}
          </div>
          <input ref={picker} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void run("profile", square(f).then((jpeg) => api("/account/photo", { method: "PUT", body: { jpeg } }), () => { throw new Error("That picture could not be read."); }), "Picture saved."); }} />
        </div>
        <form onChange={() => setChanged(true)} onSubmit={(e) => { e.preventDefault(); void run("profile", api("/account", { method: "PATCH", body: Object.fromEntries(new FormData(e.currentTarget)) }), "Profile saved."); }}>
          <div className={css.fields}>
            <label>Full name<input name="name" key={me.name} defaultValue={me.name} required maxLength={80} autoComplete="name" /></label>
            <label>Login<input value={login} readOnly aria-describedby="login-note" /></label>
            <label>Location<input name="location" key={me.location} defaultValue={me.location} maxLength={80} autoComplete="address-level2" placeholder="City, country" /></label>
            <label>Time zone
              <select name="zone" value={zone} disabled={!mine} onChange={(e) => setPicked(e.target.value)}>
                {[...new Set([zone, ...zoneNames()])].filter(Boolean).map((z) => <option key={z} value={z}>{z.replace(/_/g, " ")}</option>)}
              </select>
            </label>
          </div>
          <p id="login-note" className={css.note}>The login comes from Tailscale or this computer and can not be changed here. Your history belongs to it.
            {mine && here && here !== zone && <> <button type="button" className="link" onClick={() => { setPicked(here); setChanged(true); }}>Use this computer's time zone</button></>}</p>
          <div className={css.save}><button className="main" disabled={!changed}>Save changes</button><Said at="profile" /></div>
        </form>
      </Card>

      <Card id="library" icon="library" title="Library">
        {mine ? <dl className={css.facts}>
          <Fact icon="shield" name="Role">{me.owner ? "Owner" : "Reader"}</Fact>
          <Fact icon="services" name="Computer">{mine.computer || "This computer"}</Fact>
          <Fact icon="cards" name="Collections"><Link href="/library">{mine.collections.toLocaleString()}</Link></Fact>
          <Fact icon="recent" name="Your history"><Link href="/recent">{many(mine.questions, "question")}, {many(mine.searches, "search", "searches")}</Link> and <Link href="/activity">{many(mine.books, "book read", "books read")}</Link></Fact>
          {mine.since && <Fact icon="date" name="Member since">{date(mine.since, { month: "long", year: "numeric" })}</Fact>}
        </dl> : mineError ? <><Problem text="Could not load your library details." /><button onClick={() => reloadMine()}>Try again</button></> : <p className="quiet">Loading your library details.</p>}
      </Card>

      <Card id="security" icon="lock" title="Security">
        <dl className={css.facts}>
          <Fact icon="user" name="Signed in with">{me.user === "local" ? "This computer" : "Tailscale"}</Fact>
          <Fact icon="lock" name="Password" action={<button aria-expanded={asking} onClick={() => setAsking(!asking)}>{asking ? "Cancel" : me.password ? "Change" : "Set a password"}</button>}>{me.password ? "Asked for on each new device, and again after 30 days" : "Not set"}</Fact>
        </dl>
        {asking && <form className={css.password} onSubmit={async (e) => { e.preventDefault(); const f = e.currentTarget, d = new FormData(f); if (d.get("password") !== d.get("again")) return setSaid({ where: "password", text: "The two new passwords are different.", bad: true }); if (await run("password", api("/account/password", { body: { current: d.get("current") ?? undefined, password: d.get("password") } }), "Password saved. Other devices have to sign in again.")) setAsking(false); }}>
          <p className={css.note}>A password keeps other people who use this device out of your library. It does not encrypt the files or the database on the disk. If you forget it, the README explains how to remove it on the computer that runs Bookhound.</p>
          <input hidden readOnly autoComplete="username" value={me.user} />
          <div className={css.fields}>
            {me.password && <label className={css.whole}>Current password<input name="current" type="password" required autoComplete="current-password" /></label>}
            <label>{me.password ? "New password" : "Password"}, at least 8 characters<input name="password" type="password" minLength={8} maxLength={200} required autoComplete="new-password" /></label>
            <label>The same again<input name="again" type="password" required autoComplete="new-password" /></label>
          </div>
          <div className={css.save}><button className="main">Save password</button>
            {me.password && <button type="button" onClick={(e) => { const current = (e.currentTarget.form!.elements.namedItem("current") as HTMLInputElement).value; void run("password", api("/account/password", { body: { current, password: "" } }), "Password removed. Bookhound opens without asking.").then((ok) => { if (ok) setAsking(false); }); }}>Remove password</button>}</div>
        </form>}
        <Said at="password" />
        {me.password && devices && <>
          <h3>Signed-in devices</h3>
          <dl className={css.facts}>{devices.sessions.map((s, i) => <Fact key={i} icon="device" name={s.device || "Another browser"}>{s.current ? "This device" : `Since ${date(s.started, { day: "numeric", month: "short", year: "numeric" })}`}</Fact>)}</dl>
          <div className={css.save}><button disabled={!others} onClick={() => void run("sessions", api("/account/sessions", { method: "DELETE" }), "Other devices are signed out.")}>Sign out other devices</button><Said at="sessions" /></div>
        </>}
        {me.password && devicesError && <Problem text="Could not load the devices. Try again." />}
      </Card>

      <Card id="preferences" icon="settings" title="Preferences">
        <dl className={css.facts}>
          <Fact icon="colours" name="Colours"><Appearance /></Fact>
          <Fact icon="bell" name="Notifications" action={<Link className="button" href="/account/notifications">Change</Link>}>What Bookhound tells you about, and when</Fact>
        </dl>
      </Card>

      <p className={css.foot}>Bookhound {process.env.VERSION}, open source under the Apache License 2.0. <i>Exploro.</i> I search it out.</p>
    </div>
  );
}
