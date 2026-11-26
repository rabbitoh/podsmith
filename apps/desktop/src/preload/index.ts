import { contextBridge, ipcRenderer } from 'electron'
import type { PodsmithBridge } from './types'

const bridge: PodsmithBridge = {
  getBackend: () => ipcRenderer.invoke('backend:get'),
  restartBackend: () => ipcRenderer.invoke('backend:restart'),
  onBackendStatus: (cb) => {
    const listener = (_e: unknown, msg: string): void => cb(msg)
    ipcRenderer.on('backend:status', listener)
    return () => ipcRenderer.removeListener('backend:status', listener)
  },
  getConfig: () => ipcRenderer.invoke('config:get'),
  setDataDir: (dir) => ipcRenderer.invoke('config:setDataDir', dir),
  setFirstRunDone: (done) => ipcRenderer.invoke('config:setFirstRunDone', done),
  chooseFolder: (title) => ipcRenderer.invoke('dialog:chooseFolder', title),
  reveal: (path) => ipcRenderer.invoke('shell:reveal', path),
  openPath: (path) => ipcRenderer.invoke('shell:openPath', path),
  openFolder: (parts) => ipcRenderer.invoke('shell:openFolder', parts),
  saveCopy: (path, defaultName) => ipcRenderer.invoke('file:saveCopy', path, defaultName),
  copyImage: (path) => ipcRenderer.invoke('clipboard:copyImage', path),
  installFfmpeg: () => ipcRenderer.invoke('system:installFfmpeg'),
  secrets: {
    status: () => ipcRenderer.invoke('secrets:status'),
    setAnthropic: (key) => ipcRenderer.invoke('secrets:setAnthropic', key),
    setUnsloth: (key) => ipcRenderer.invoke('secrets:setUnsloth', key)
  }
}

contextBridge.exposeInMainWorld('podsmith', bridge)
