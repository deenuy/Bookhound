// The only things the page cannot do by itself: open the system folder picker, learn where a dropped folder is,
// say whether the library is kept on another computer, and ask to try the connection again.
const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("bookhound", {
  chooseFolder: () => ipcRenderer.invoke("choose-folder"),
  pathOf: (file) => webUtils.getPathForFile(file),
  remote: ipcRenderer.sendSync("remote-mode"),
  retry: () => ipcRenderer.invoke("retry"),
});
