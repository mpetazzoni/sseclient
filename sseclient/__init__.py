"""
Server Side Events (SSE) client for Python.

Provides a generator of SSE received through an existing HTTP response.
"""

import logging

__author__ = "Maxime Petazzoni <maxime.petazzoni@bulix.org>"
__email__ = "maxime.petazzoni@bulix.org"
__all__ = ["SSEClient"]

_FIELD_SEPARATOR = ":"


class SSEClient:
    """Implementation of a SSE client.

    See http://www.w3.org/TR/2009/WD-eventsource-20091029/ for the
    specification.
    """

    def __init__(self, event_source, char_enc="utf-8"):
        """Initialize the SSE client over an existing, ready to consume
        event source.

        The event source is expected to be a binary stream and have a close()
        method. That would usually be something that implements
        io.BinaryIOBase, like an httplib or urllib3 HTTPResponse object.
        """
        self._logger = logging.getLogger(self.__class__.__module__)
        self._logger.debug("Initialized SSE client from event source %s", event_source)
        self._event_source = event_source
        self._char_enc = char_enc

    def _read(self):
        """Read the incoming event source stream and yield event chunks.

        Unfortunately it is possible for some servers to decide to break an
        event into multiple HTTP chunks in the response. It is thus necessary
        to correctly stitch together consecutive response chunks and find the
        SSE delimiter (empty new line) to yield full, correct event chunks."""
        data = bytearray()
        pending_cr = False
        for chunk in self._event_source:
            for line in chunk.splitlines(True):
                # A CRLF split between chunks is still a single line ending.
                if pending_cr:
                    pending_cr = False
                    if line == b"\n":
                        continue
                if line.endswith(b"\r\n"):
                    line = line[:-2] + b"\n"
                elif line.endswith(b"\r"):
                    line = line[:-1] + b"\n"
                    pending_cr = True
                data.extend(line)
                if data.endswith(b"\n\n"):
                    yield bytes(data)
                    data.clear()
        if data:
            yield bytes(data)

    def events(self):
        first_line = True
        for chunk in self._read():
            event = Event()
            data_lines = []
            # Split before decoding so splitlines() only uses \r and \n
            for line in chunk.splitlines():
                # Decode the line.
                line = line.decode(self._char_enc, errors="replace")
                if first_line:
                    line = line.removeprefix("\ufeff")
                    first_line = False

                # Lines starting with a separator are comments and are to be
                # ignored.
                if not line.strip() or line.startswith(_FIELD_SEPARATOR):
                    continue

                data = line.split(_FIELD_SEPARATOR, 1)
                field = data[0]

                # Ignore unknown fields.
                if field not in event.__dict__:
                    self._logger.debug(
                        "Saw invalid field %s while parsing Server Side Event", field
                    )
                    continue

                if len(data) > 1:
                    # From the spec:
                    # "If value starts with a single U+0020 SPACE character,
                    # remove it from value."
                    if data[1].startswith(" "):
                        value = data[1][1:]
                    else:
                        value = data[1]
                else:
                    # If no value is present after the separator,
                    # assume an empty value.
                    value = ""

                # From the spec: an id field whose value contains U+0000 NULL
                # is ignored.
                if field == "id" and "\0" in value:
                    self._logger.debug(
                        "Ignored id field with U+0000 NULL while parsing "
                        "Server Side Event"
                    )
                    continue

                # The data field may come over multiple lines and their values
                # are concatenated with each other.
                if field == "data":
                    data_lines.append(value)
                elif field == "retry":
                    if value.isascii() and value.isdecimal():
                        event.retry = value
                else:
                    event.__dict__[field] = value

            # Events with no data are not dispatched.
            if not data_lines:
                continue

            event.data = "\n".join(data_lines)

            # Empty event names default to 'message'
            event.event = event.event or "message"

            # Dispatch the event
            self._logger.debug("Dispatching %s...", event)
            yield event

    def close(self):
        """Manually close the event source stream."""
        self._event_source.close()


class Event:
    """Representation of an event from the event stream."""

    def __init__(self, id=None, event="message", data="", retry=None):
        self.id = id
        self.event = event
        self.data = data
        self.retry = retry

    def __str__(self):
        s = f"{self.event} event"
        if self.id:
            s += f" #{self.id}"
        if self.data:
            s += ", {} byte{}".format(len(self.data), "s" if len(self.data) else "")
        else:
            s += ", no data"
        if self.retry:
            s += f", retry in {self.retry}ms"
        return s
