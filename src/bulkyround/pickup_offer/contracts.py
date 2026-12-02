from dataclasses import dataclass


@dataclass(frozen=True)
class Receipt:
    edition: int
    settings_stamp: str
    signal_head: int
    request: str
    response: dict

    def summary(self):
        return {
            'edition': self.edition,
            'settings_stamp': self.settings_stamp,
            'signal_head': self.signal_head,
            'request': self.request,
            **self.response,
        }
