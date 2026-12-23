require('./env').loadWorkerEnv();
const { pollLoop } = require('./api/generate-module-scorm-video');
pollLoop().catch(error => { console.error('SCORM worker crashed:', error); process.exit(1); });
