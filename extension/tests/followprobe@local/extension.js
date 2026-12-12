// Test-only extension used by scripts/headless-follow-smoke.sh: turns
// listening on against scripts/fake_engine.py, which answers and then reads
// the answer aloud, and logs how the card scrolls. Never installed by
// install.sh.
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const log = msg => console.log(`FOLLOWPROBE ${msg}`);

export default class Probe extends Extension {
    enable() {
        this._run().then(() => log('DONE'))
            .catch(e => log(`ERROR ${e.message}\n${e.stack}`));
    }

    _wait(ms) {
        return new Promise(resolve => {
            this._id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
                this._id = 0;
                resolve();
                return GLib.SOURCE_REMOVE;
            });
        });
    }

    async _until(what, test, ms = 30000) {
        for (let t = 0; t < ms; t += 50) {
            if (test())
                return;
            await this._wait(50);
        }
        throw new Error(`timed out waiting for ${what}`);
    }

    async _run() {
        await this._wait(3000);
        const ext = Main.extensionManager.lookup('ponto@local').stateObj;
        const panel = ext._panel;
        const settings = ext._settings;
        const adj = panel._vadj;
        const send = msg => ext._client.send(msg);
        const hear = text => panel.hearSpeech(text);
        // A short card, so the answer overflows it.
        settings.set_int('panel-height', 320);
        send({type: 'listen', on: true});
        await this._until('an answer', () => panel._answers.length === 1);

        await this._until('the voice to scroll', () => adj.value > 60, 60000);
        log(`following: moved=true pos=${panel._follower.pos}`);
        await this._wait(4000);
        {
            const line = panel._wordLine(panel._follower.pos);
            const centre = line.y + line.height / 2 - panel._glideTarget;
            const wanted = adj.page_size * 0.33;
            const end = adj.upper - adj.page_size;
            log(`line: ok=${panel._glideTarget < end && Math.abs(centre - wanted) <= 1.5 * line.height} ` +
                `centre=${centre} wanted=${wanted} line=${line.height} value=${adj.value} end=${end}`);
        }

        // From here on the probe is the voice.
        send({type: 'listen', on: false});
        await this._wait(800);
        const words = panel._answers[0].label.clutter_text.get_text().split(/\s+/);
        const read = async (from, to) => {
            for (let i = from; i < to; i += 2) {
                hear(words.slice(Math.max(0, i - 10), i + 2).join(' '));
                await this._wait(60);
            }
        };
        const held = async (ms, action) => {
            const before = adj.value;
            await action();
            await this._wait(ms);
            return adj.value === before;
        };

        // Scrolling by hand in the middle of a glide stops it at once, and the
        // voice stays off until the next answer.
        await read(0, 70);
        const gliding = Boolean(panel._glideId);
        panel.scroll(-1);
        const afterScroll = adj.value;
        await this._wait(1500);
        log(`manual: held=${gliding && adj.value === afterScroll}`);
        await read(40, 100);
        log(`paused: held=${adj.value === afterScroll}`);

        // Scrolled by hand long ago and still reading aloud: an automatic
        // answer must not take over.
        panel._lastScroll = panel._lastVoice = -Infinity;
        const view = panel._visibleWords().first;
        await read(view, view + 10);
        log(`reading while paused: protected=${panel._isReading()} held=${adj.value === afterScroll}`);

        // With follow-pause off it lets go for 2 s and then picks up in view.
        settings.set_boolean('follow-pause', false);
        panel.scroll(-1);
        const released = adj.value;
        await this._wait(2100);
        const first = panel._visibleWords().first;
        await read(first, first + 80);
        await this._wait(1500);
        log(`resumed: moved=${adj.value > released + 20} from=${released} to=${adj.value}`);

        settings.set_boolean('follow-speech', false);
        const from = panel._follower.pos;
        log(`off: held=${await held(1000, () => read(from, from + 20))}`);
        settings.set_boolean('follow-speech', true);

        // Reading counts as reading: an automatic answer does not take over,
        // then advances once reading finishes.
        panel._lastScroll = -Infinity;
        await read(from, from + 10);
        panel.startAnswer(1001, 'auto');
        panel.appendDelta(1001, 'Para escolher entre Kafka e RabbitMQ eu olho o padrão de consumo.');
        panel.endAnswer(1001);
        log(`auto while reading: kept=${panel._current === panel._answers[0]}`);
        await read(words.length - 6, words.length);
        log(`auto advances on finish: current=${panel._current.id}`);

        panel._follower.pos = panel._words().length - 1;
        panel._lastVoice = GLib.get_monotonic_time() / 1000;
        panel.startAnswer(1003, 'auto');
        log(`auto after finishing: current=${panel._current.id}`);
        panel.appendDelta(1003, 'Uma resposta que ninguém começou a ler ainda. '.repeat(5));
        panel.endAnswer(1003);
        panel.startAnswer(1004, 'auto');
        panel.appendDelta(1004, 'Primeiro avaliamos latência, depois durabilidade e retenção de mensagens no broker. '.repeat(3));
        panel.endAnswer(1004);
        log(`next auto, not read yet: current=${panel._current.id}`);

        // Stopping mid-answer lets the waiting automatic answer take over after VOICE_MS.
        hear('Primeiro avaliamos latência depois durabilidade');
        panel.startAnswer(1005, 'auto');
        panel.appendDelta(1005, 'No Kafka os eventos ficam retidos em log particionado para múltiplos consumidores.');
        panel.endAnswer(1005);
        await this._wait(3300);
        log(`auto advances on pause: current=${panel._current.id}`);

        // Starting to read a waiting automatic answer switches to it immediately.
        hear('No Kafka os eventos ficam retidos');
        panel.startAnswer(1006, 'auto');
        panel.appendDelta(1006, 'Já no RabbitMQ o roteamento por exchanges facilita filas de tarefas tradicionais.');
        panel.endAnswer(1006);
        hear('Já no RabbitMQ o roteamento por exchanges');
        log(`auto advances on reading next: current=${panel._current.id}`);

        // Changing the interface language only changes the texts.
        await this._wait(1500);
        settings.set_string('language', 'en');
        panel.setState({...panel._state, error: {text: 'no API key for Claude',
            code: 'error.missing_key', params: {provider: 'Claude'}}});
        const texts = () => [panel._cardTitle.text, panel._status.text, panel._toastLabel.text,
            panel._menuRows[0].desc.text, panel._gearButton.accessible_name].join(' | ');
        const place = () => JSON.stringify([panel._current.id, panel._answers.length, panel._counter.text,
            panel._answers[0].label.text, adj.value, panel._geometry(), panel._dockRect?.y]);
        await this._wait(500);
        log(`english: ${texts()}`);
        const before = place();
        settings.set_string('language', 'pt_BR');
        await this._wait(500);
        log(`portuguese: ${texts()}`);
        log(`language change: kept=${place() === before}`);
        settings.set_string('language', 'xx');
        panel.setState({...panel._state, error: null});

        panel.startAnswer(1002, 'ask');
        log(`new answer: pos=${panel._follower.pos} current=${panel._current.id}`);
        hear('qualquer coisa');
        panel.clear();
        hear('qualquer coisa');
        log(`cleared: gliding=${Boolean(panel._glideId)}`);
    }

    disable() {
        if (this._id)
            GLib.source_remove(this._id);
        this._id = 0;
    }
}
