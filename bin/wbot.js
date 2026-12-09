#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const usage = `W-BOT Hub (wbot-lab) — Windows local chat & intelligence hub

Usage:
  wbot-hub --data-dir ABSOLUTE_PATH [--python PATH] [--chat NAME]... [--group NAME] [--allow-all-chats] [--wechat-dir ABSOLUTE_PATH] [--account NAME] [--timezone IANA_TZ] [--auto] [--watch] [--browser] [--port PORT]
  wbot-hub mcp --data-dir ABSOLUTE_PATH [--python PATH] [--timezone IANA_TZ] [--wechat-dir ABSOLUTE_PATH] [--account NAME] [--allow-all-chats] [--enable-live-sync]
  wbot-hub boards --data-dir ABSOLUTE_PATH [--python PATH] [--chat NAME] [--out PATH] [--anonymize] [--timezone IANA_TZ]
  wbot-hub doctor --data-dir ABSOLUTE_PATH [--python PATH] [--wechat-dir ABSOLUTE_PATH] [--account NAME] [--timezone IANA_TZ]
  wbot-hub diagnostics --data-dir ABSOLUTE_PATH [--python PATH] [--timezone IANA_TZ]
  wbot-hub tray --data-dir ABSOLUTE_PATH [--python PATH] [--wechat-dir ABSOLUTE_PATH] [--account NAME] [--allow-all-chats] [--timezone IANA_TZ] [--browser] [--port PORT]

--data-dir         Required writable location for analysis DB, temporary files and reports.
--python           Existing Python 3.10+ executable; alternatively set WBOT_PYTHON.
--chat             Authorized group or private/self chat name or ID (repeatable).
--group            Legacy alias for --chat.
--allow-all-chats  Allow discovering and syncing any local WeChat chat (default off).
--wechat-dir       The absolute path containing WeChat account directories.
--account          Select a specific WeChat account directory name when multiple accounts exist.
--timezone         IANA timezone for calendar reports (default Asia/Shanghai, e.g. Asia/Singapore or America/Phoenix).
--version, -v      Print W-BOT Hub version and exit.
--auto             Enable daily updates on first run; requires --chat/--group and --wechat-dir.
--watch            Start near-real-time intelligence monitor & alert watcher on launch.
--browser          Open the local interface in an isolated browser profile.
--port             Localhost port for the dashboard (default 8765).
--enable-live-sync Allow MCP tools to list/sync live WeChat chats when --wechat-dir is also provided.
--out              Output HTML file or directory for boards subcommand.
--anonymize        Mask sender names when exporting boards HTML.

Data stays local unless an MCP client or configured LLM forwards results elsewhere.
See README.md for dependencies and limitations.
`;

function fail(message) {
  process.stderr.write(message + '\n\n' + usage);
  process.exitCode = 1;
}

function main(argv) {
  if (argv.includes('--help') || argv.includes('-h')) {
    process.stdout.write(usage);
    return;
  }
  if (argv.includes('--version') || argv.includes('-v')) {
    const pkg = JSON.parse(fs.readFileSync(path.resolve(__dirname, '..', 'package.json'), 'utf8'));
    process.stdout.write('wbot-hub v' + pkg.version + '\n');
    return;
  }
  let mode = 'web';
  if (['mcp', 'boards', 'doctor', 'diagnostics', 'tray'].includes(argv[0])) { mode = argv[0]; argv = argv.slice(1); }
  const args = {};
  const chats = [];
  const valueFlags = new Set(['--data-dir', '--python', '--group', '--chat', '--wechat-dir', '--account', '--port', '--timezone', '--out']);
  const boolFlags = new Set(['--auto', '--watch', '--browser', '--allow-all-chats', '--enable-live-sync', '--anonymize']);
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    if (boolFlags.has(key)) { args[key] = true; continue; }
    if (!valueFlags.has(key) || i + 1 >= argv.length) {
      return fail('Unknown or incomplete option: ' + key);
    }
    if (argv[i + 1].startsWith('--')) return fail('Missing value for ' + key);
    const val = argv[++i];
    if (key === '--chat' || key === '--group') chats.push(val);
    else args[key] = val;
  }
  const data = args['--data-dir'] || process.env.WBOT_DATA_DIR;
  if (!data || !path.isAbsolute(data)) return fail('--data-dir must be an absolute path.');
  const root = path.resolve(__dirname, '..');
  const relativeData = path.relative(root, path.resolve(data));
  if (!relativeData || (!relativeData.startsWith('..' + path.sep) && relativeData !== '..' && !path.isAbsolute(relativeData))) {
    return fail('Choose a data directory outside the package source directory.');
  }
  const legacyGroup = process.env.WBOT_GROUP || '';
  if (!chats.length && legacyGroup) chats.push(legacyGroup);
  const group = chats[0] || '';
  const wechat = args['--wechat-dir'] || process.env.WBOT_WECHAT_DIR || '';
  if (wechat && !path.isAbsolute(wechat)) return fail('--wechat-dir must be an absolute path.');
  if (args['--auto'] && (!chats.length || !wechat)) return fail('--auto requires --chat/--group and --wechat-dir.');
  if (args['--port'] && (!/^\d+$/.test(args['--port']) || Number(args['--port']) < 1 || Number(args['--port']) > 65535)) return fail('--port must be an integer from 1 to 65535.');
  if (mode === 'mcp' && (args['--auto'] || args['--browser'] || args['--port'])) return fail('mcp mode does not accept --auto, --browser, or --port.');
  if (mode === 'boards' && (args['--auto'] || args['--browser'] || args['--port'])) return fail('boards mode does not accept --auto, --browser, or --port.');
  if (mode === 'doctor' || mode === 'diagnostics') {
    if (args['--auto'] || args['--browser'] || args['--port']) return fail(`${mode} mode does not accept --auto, --browser, or --port.`);
  }

  const runtime = path.join(path.resolve(data), 'runtime');
  const temp = path.join(runtime, 'tmp');
  const dirs = {
    TMP: temp, TEMP: temp, TMPDIR: temp,
    USERPROFILE: path.join(runtime, 'profile'),
    APPDATA: path.join(runtime, 'appdata'),
    LOCALAPPDATA: path.join(runtime, 'localappdata'),
  };
  try { for (const dir of Object.values(dirs)) fs.mkdirSync(dir, { recursive: true }); }
  catch (error) { return fail('Cannot prepare the data directory: ' + error.message); }
  const env = {
    ...process.env,
    WBOT_ORIG_USERPROFILE: process.env.WBOT_ORIG_USERPROFILE || process.env.USERPROFILE || '',
    WBOT_ORIG_APPDATA: process.env.WBOT_ORIG_APPDATA || process.env.APPDATA || '',
    WBOT_ORIG_LOCALAPPDATA: process.env.WBOT_ORIG_LOCALAPPDATA || process.env.LOCALAPPDATA || '',
    WBOT_ORIG_TEMP: process.env.WBOT_ORIG_TEMP || process.env.TEMP || '',
    ...dirs,
    WBOT_DATA_DIR: path.resolve(data),
    WBOT_GROUP: group,
    WBOT_CHATS: chats.length ? JSON.stringify(chats) : (process.env.WBOT_CHATS || ''),
    WBOT_WECHAT_DIR: wechat,
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONIOENCODING: 'utf-8',
  };
  if (args['--allow-all-chats']) env.WBOT_ALLOW_ANY_CHAT = '1';
  if (args['--account']) env.WBOT_WECHAT_ACCOUNT = args['--account'];
  if (args['--enable-live-sync']) env.WBOT_MCP_LIVE_SYNC = '1';
  if (args['--timezone']) env.WBOT_TIMEZONE = args['--timezone'];
  if (args['--auto']) env.WBOT_AUTO_REPORTS = '1';
  if (args['--watch']) env.WBOT_MONITOR = '1';
  if (args['--port']) env.WBOT_PORT = args['--port'];
  const python = args['--python'] || process.env.WBOT_PYTHON || 'python';
  let scriptName = 'local_app.py';
  if (mode === 'mcp') scriptName = 'mcp_server.py';
  else if (mode === 'boards') scriptName = 'visual_boards.py';
  else if (mode === 'doctor' || mode === 'diagnostics' || mode === 'tray') scriptName = 'tray_app.py';
  const script = path.join(root, scriptName);
  const childArgs = ['-B', '-u', script];
  if (mode === 'web' && args['--browser']) childArgs.push('--browser');
  if (mode === 'boards') {
    childArgs.push('--data-dir', path.resolve(data));
    if (group) childArgs.push('--group', group);
    if (args['--out']) childArgs.push('--out', args['--out']);
    if (args['--anonymize']) childArgs.push('--anonymize');
  } else if (mode === 'doctor') {
    childArgs.push('doctor');
    if (wechat) childArgs.push('--wechat-dir', wechat);
  } else if (mode === 'diagnostics') {
    childArgs.push('diagnostics');
  } else if (mode === 'tray') {
    childArgs.push('tray', '--port', args['--port'] || '8765');
    if (args['--browser']) childArgs.push('--browser');
  }
  const child = spawn(python, childArgs, { stdio: 'inherit', cwd: root, env, windowsHide: true });
  child.on('error', error => { process.stderr.write('Unable to start Python: ' + error.message + '\n'); process.exitCode = 1; });
  child.on('exit', (code, signal) => { process.exitCode = code === null ? (signal ? 1 : 0) : code; });
  for (const signal of ['SIGINT', 'SIGTERM']) {
    process.on(signal, () => { if (!child.killed) child.kill(signal); });
  }
}

main(process.argv.slice(2));
