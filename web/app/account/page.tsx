"use client";
import { useRef, useState } from "react";
import { Appearance, Avatar, useMe } from "@/components/Shell";
import { Problem } from "@/components/ui";
import { api } from "@/lib";

/** Cuts the middle square out of a picture and shrinks it, so the original never leaves the page. */
async function square(file: File, size = 256) {
  const img = await createImageBitmap(file), side = Math.min(img.width, img.height);
  const c = Object.assign(document.createElement("canvas"), { width: size, height: size }), g = c.getContext("2d")!;
  g.fillStyle = "#fff";
  g.fillRect(0, 0, size, size);
  g.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, size, size);
  return c.toDataURL("image/jpeg", 0.86).split(",")[1];
}

export default function Page() {
  const { me, reload } = useMe();
  const picker = useRef<HTMLInputElement>(null);
  const [said, setSaid] = useState({ where: "", text: "", bad: false });
  const run = (where: string, work: Promise<unknown>, text: string) => work.then(() => { setSaid({ where, text, bad: false }); reload(); return true; }, (e) => { setSaid({ where, text: e.message, bad: true }); return false; });
  const Said = ({ at }: { at: string }) => said.where !== at ? null : said.bad ? <Problem text={said.text} /> : <p className="quiet" role="status">{said.text}</p>;
  return (
    <div className="narrow settings">
      <h1>Account</h1>
      <section>
        <h2>Profile</h2>
        <div className="picture"><Avatar size={72} />
          <button onClick={() => picker.current?.click()}>{me.photo ? "Change picture" : "Add a picture"}</button>
          {me.photo && <button onClick={() => run("profile", api("/account/photo", { method: "DELETE" }), "Picture removed.")}>Remove picture</button>}
          <input ref={picker} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void run("profile", square(f).then((jpeg) => api("/account/photo", { method: "PUT", body: { jpeg } }), () => { throw new Error("That picture could not be read."); }), "Picture saved."); }} />
        </div>
        <form className="fields" onSubmit={(e) => { e.preventDefault(); void run("profile", api("/account", { method: "PATCH", body: { name: new FormData(e.currentTarget).get("name") } }), "Name saved."); }}>
          <label>Name<input name="name" key={me.name} defaultValue={me.name} required maxLength={80} autoComplete="name" /></label>
          <Said at="profile" />
          <div className="actions"><button className="main">Save</button></div>
        </form>
      </section>
      <section><h2>Colours</h2><Appearance /></section>
      <section>
        <h2>Sign-in</h2>
        <p>{me.password ? "Bookhound asks for your password on this device after 30 days, or after you sign out." : "No password is set, so Bookhound opens without asking."}</p>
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
      </section>
      <section><h2>About</h2><p><i>Exploro.</i> I search it out.</p><p className="quiet">Bookhound {process.env.VERSION}, open source under the Apache License 2.0.</p></section>
    </div>
  );
}
