# Security

Report a problem privately with "Report a vulnerability" on the Security tab of this repository. Please do not open a public issue. Say what a person could do, how to repeat it and which version you used. Do not attach private documents.

Only the newest version gets fixes. There is no paid bounty and no promised answer time. A fix is published with credit to you, unless you would rather not be named.

What Bookhound is meant to guarantee:

- A reader never sees the text, title or existence of a document outside their collections.
- A collection that has opted out of AI is never sent to a model.
- Services listen on localhost only. The desktop app also requires a key that changes at each start.
- Text inside documents can not make the agent act. Its tools only read, and only what the reader may see.
- With a password set, nothing from the library is answered without signing in. It does not protect the files or the database on the disk.
- HTML and images from an EPUB can not run scripts or load anything from the network.

Not covered: another person with access to your computer account, and publishing the server to the open internet. Use Tailscale Serve, not Funnel.
