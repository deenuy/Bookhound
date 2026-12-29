// The only things the page cannot do by itself: open the system folder picker, learn where a dropped folder is,
// say whether the library is kept on another computer, ask to try the connection again, and, from the connect page only, name that computer.
const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("bookhound", {
  chooseFolder: () => ipcRenderer.invoke("choose-folder"),
  pathOf: (file) => webUtils.getPathForFile(file),
  remote: ipcRenderer.sendSync("remote-mode"),
  retry: () => ipcRenderer.invoke("retry"),
  connect: (address) => ipcRenderer.invoke("connect", address),
});

// Marks the page before it is drawn, so that nothing moves. The styles are in web/app/globals.css.
const frame = (value) => { if (value) document.documentElement.dataset.frame = value; else delete document.documentElement.dataset.frame; };
const first = ipcRenderer.sendSync("frame");
if (document.documentElement) frame(first);
else new MutationObserver((_, seen) => { if (document.documentElement) { seen.disconnect(); frame(first); } }).observe(document, { childList: true });
ipcRenderer.on("frame", (_, value) => frame(value));
