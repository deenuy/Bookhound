// The only two things the page cannot do by itself: open the system folder picker, and learn where a dropped folder is.
const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("bookhound", {
  chooseFolder: () => ipcRenderer.invoke("choose-folder"),
  pathOf: (file) => webUtils.getPathForFile(file),
});
