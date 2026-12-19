'use strict';

const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('SITE_MANAGER_LOCAL_APP', true);
