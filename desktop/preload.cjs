'use strict';

const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('SITE_MANAGER_DESKTOP', true);
