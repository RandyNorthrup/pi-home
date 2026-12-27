-- Made by Pi Home (scripts/sound.sh)
-- WirePlumber waits two seconds before it moves the sound of headphones that are gone, because a headset
-- goes away for a moment when it changes to phone calls. Here they only play, so nobody has to wait.
SimpleEventHook {
  name = "pi-home/back-at-once",
  after = { "linking/bluez-session-item-removed", "linking/rescan-trigger" },
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "session-item-removed" },
      Constraint { "device.api", "=", "bluez5" },
    },
    EventInterest {
      Constraint { "event.type", "=", "metadata-changed" },
      Constraint { "metadata.name", "=", "default" },
      Constraint { "event.subject.key", "=", "default.audio.sink" },
    },
  },
  execute = function (event)
    event:get_source ():call ("schedule-rescan", "linking")
  end
}:register ()
