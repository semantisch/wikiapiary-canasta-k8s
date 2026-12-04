"""Isolated rehearsal-only SMTP sink. Never forwards messages."""
from pathlib import Path
import json
import socketserver
import time
import uuid


class SMTP(socketserver.StreamRequestHandler):
    timeout = 20

    def reply(self, text):
        self.wfile.write((text + '\r\n').encode())
        self.wfile.flush()

    def handle(self):
        sender, recipients = None, []
        self.reply('220 staging.invalid rehearsal SMTP capture')
        while raw := self.rfile.readline(65537):
            if len(raw) > 65536:
                self.reply('500 Line too long')
                return
            command = raw.decode(errors='replace').strip()
            verb = command.split(' ', 1)[0].upper()
            if verb in ('HELO', 'EHLO'):
                self.reply('250 staging.invalid')
            elif verb == 'MAIL':
                sender, recipients = command[5:], []
                self.reply('250 OK')
            elif verb == 'RCPT' and sender:
                recipients.append(command[5:])
                self.reply('250 OK')
            elif verb == 'DATA' and recipients:
                self.reply('354 End with a single dot')
                message = bytearray()
                while line := self.rfile.readline(65537):
                    if line == b'.\r\n':
                        break
                    message.extend(line[1:] if line.startswith(b'..') else line)
                    if len(message) > 8 * 1024 * 1024:
                        self.reply('552 Too large')
                        return
                else:
                    return
                identity = str(time.time_ns()) + '-' + uuid.uuid4().hex
                directory = Path('/messages')
                directory.mkdir(exist_ok=True)
                (directory / (identity + '.eml')).write_bytes(message)
                (directory / (identity + '.json')).write_text(json.dumps({
                    'sender': sender, 'recipients': recipients, 'bytes': len(message)
                }))
                self.reply('250 Captured, no delivery attempted')
                sender, recipients = None, []
            elif verb == 'RSET':
                sender, recipients = None, []
                self.reply('250 OK')
            elif verb == 'NOOP':
                self.reply('250 OK')
            elif verb == 'QUIT':
                self.reply('221 Bye')
                return
            else:
                self.reply('502 Unsupported command')


if __name__ == '__main__':
    with socketserver.ThreadingTCPServer(('0.0.0.0', 1025), SMTP) as server:
        server.serve_forever()
