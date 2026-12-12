// Connection to the engine: Unix socket, one JSON object per line. Reconnects
// every 2 s while the engine is down; sends while disconnected are dropped.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const RECONNECT_MS = 2000;

export class EngineClient {
    constructor(path, onMessage, onConnectionChange) {
        this._path = path;
        this._onMessage = onMessage;
        this._onConnectionChange = onConnectionChange;
        this._conn = null;
        this._input = null;
        this._cancellable = null;
        this._retryId = 0;
        this._destroyed = false;
        this._connected = false;
    }

    connect() {
        if (this._destroyed || this._conn)
            return;
        this._cancellable = new Gio.Cancellable();
        const client = new Gio.SocketClient();
        const address = Gio.UnixSocketAddress.new(this._path);
        client.connect_async(address, this._cancellable, (obj, res) => {
            try {
                this._conn = obj.connect_finish(res);
            } catch (e) {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    this._scheduleRetry();
                return;
            }
            this._input = new Gio.DataInputStream({
                base_stream: this._conn.get_input_stream(),
                close_base_stream: false,
            });
            this._setConnected(true);
            this._readLine();
        });
    }

    get connected() {
        return this._connected;
    }

    send(obj) {
        if (!this._conn)
            return false;
        try {
            const bytes = new TextEncoder().encode(`${JSON.stringify(obj)}\n`);
            this._conn.get_output_stream().write_all(bytes, null);
            return true;
        } catch (e) {
            console.warn(`ponto: send failed: ${e.message}`);
            this._drop();
            return false;
        }
    }

    _readLine() {
        const input = this._input;
        input.read_line_async(GLib.PRIORITY_DEFAULT, this._cancellable, (stream, res) => {
            let line;
            try {
                [line] = stream.read_line_finish_utf8(res);
            } catch (e) {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    this._drop();
                return;
            }
            if (line === null) {  // engine closed the socket
                this._drop();
                return;
            }
            if (line.trim()) {
                let msg = null;
                try {
                    msg = JSON.parse(line);
                } catch {
                    console.warn('ponto: ignored non-JSON line from engine');
                }
                if (msg && typeof msg.type === 'string') {
                    try {
                        this._onMessage(msg);
                    } catch (e) {
                        console.error(`ponto: handler failed: ${e.message}`);
                    }
                }
            }
            if (this._input === input)
                this._readLine();
        });
    }

    _setConnected(value) {
        if (this._connected !== value) {
            this._connected = value;
            this._onConnectionChange(value);
        }
    }

    _drop() {
        this._closeConn();
        this._setConnected(false);
        this._scheduleRetry();
    }

    _closeConn() {
        this._cancellable?.cancel();
        this._cancellable = null;
        this._input = null;
        if (this._conn) {
            try {
                this._conn.close(null);
            } catch {}
            this._conn = null;
        }
    }

    _scheduleRetry() {
        if (this._destroyed || this._retryId)
            return;
        this._retryId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, RECONNECT_MS, () => {
            this._retryId = 0;
            this.connect();
            return GLib.SOURCE_REMOVE;
        });
    }

    destroy() {
        this._destroyed = true;
        if (this._retryId) {
            GLib.source_remove(this._retryId);
            this._retryId = 0;
        }
        this._closeConn();
    }
}
