# Vodafone Automotive (My Connected Vehicle) for Home Assistant

An **unofficial** Home Assistant integration for vehicles with a Vodafone Automotive
(formerly Cobra) tracking system, the ones you follow in the *My Connected Vehicle* app.

> **Read this first**
>
> - This project is not made, supported or endorsed by Vodafone. It talks to the same
>   cloud service as the Android app (`com.cobratelematics.svr` 4.71.04) and identifies
>   itself the way that app does. Vodafone can change or block this at any time, and
>   using it may be against their terms of use. You use it at your own risk.
> - It has been tested with **one** vehicle and one account. Reading works there.
>   The commands (locate, garage mode, transport mode) have **never been tested on a
>   real vehicle**; they were only run against an imitation of the server.
> - Do not rely on it as your theft protection. It shows what the server last heard
>   from the car, which can be many hours old (see [How fresh is the data?](#how-fresh-is-the-data)).

## Installation

### Home Assistant Marketplace / HACS (custom repository)

1. Add `https://github.com/jce200/ha-vodafone-automotive` as a custom repository of type
   *Integration*.
2. Install **Vodafone Automotive (My Connected Vehicle)** and restart Home Assistant.

### Manual

1. Copy `custom_components/vodafone_automotive` into `/config/custom_components/`.
2. Restart Home Assistant.

### Set up

Go to **Settings > Devices & services > Add integration**, choose **Vodafone Automotive**
and log in with the same user name and password as in the app.

Tested with Home Assistant 2026.10.4, 2026.12.2 and 2026.12.4.

## What you get

For every vehicle in the account:

| Entity | What it shows |
|---|---|
| Device tracker | Last known position, with the time of that fix |
| Engine | Running or not, see the note below |
| Theft, Engine lock, Garage mode, Transport mode, Protection suspended | State as last reported |
| Protection | Armed or disarmed |
| Vehicle battery, Backup battery | Voltage at the last report |
| Last contact, Position time | When the car last reported, and when its position was measured |
| Last trip ended / distance / duration | Only if the subscription includes trip reports |
| Last alert, Alert (event) | The latest alert, and an event that fires once for every new alert |

Mileage, GSM signal and top speed of the last trip are disabled by default. The app never
shows the mileage, so its unit is unknown.

Alert types include `theft_alert`, `intrusion`, `unauthorised_movement`, `ignition_on`,
`device_tampering`, `gsm_jamming`, `geofence_entered`, `geofence_left`,
`vehicle_battery_low` and `backup_battery_low`.

## On your dashboard

The examples use `my_car`; replace it with the name of your vehicle. You find the real
names under **Settings > Devices & services > Vodafone Automotive**.

**The car on a map.** Edit a dashboard, choose **Add card > Map** and pick the device
tracker of the vehicle. Or paste this into a manual card:

```yaml
type: map
entities:
  - device_tracker.my_car
default_zoom: 15
```

**The details in a list.**

```yaml
type: entities
title: Car
entities:
  - device_tracker.my_car
  - binary_sensor.my_car_engine
  - sensor.my_car_protection
  - sensor.my_car_vehicle_battery
  - sensor.my_car_position_time
  - sensor.my_car_last_contact
  - sensor.my_car_last_trip_ended
  - sensor.my_car_last_trip_distance
```

Keep *Position time* or *Last contact* on the card: they tell you how old the rest is.

**Your own picture.** The map and the cards show a standard icon. Under
[Options](#options) you can set a picture per vehicle instead, for example a photo of
the car or the logo of its make.

## How fresh is the data?

The integration reads the server every 5 minutes. It never contacts the car by itself.
The server only has what the tracking device last sent, and on the vehicle this was
tested with the device reports:

- around the start of a trip, and
- when it is asked to (the refresh button in the app, or **Locate now** here).

It did **not** report when the engine was switched off. So after a drive the server kept
saying "engine on, 14.5 V" for 18 hours, until a refresh was requested.

What the integration does about that:

- **Engine** is off as soon as a trip has ended after the last report. If the report is
  more than 2 hours old and no trip settles it, the state becomes *unknown* instead of
  *running*. The attributes `reported` and `reported_at` show what the car said and when.
- **Position** is taken from every source the server offers; the newest fix wins.
  A requested position can still carry an older GPS time when the car has no fresh fix,
  for instance under a roof.
- **Battery voltage and protection state** stay as last reported. Check *Last contact*
  to see how old they are.

## Options

- **Update interval**: 5 minutes by default, 2 minutes at the least. This only reads the
  server.
- **Enable controls**: off by default. Adds a **Locate now** button and switches for
  **Garage mode** and **Transport mode**, as far as the subscription allows them. These
  contact the car and can use SMS credit. While garage or transport mode is on, theft
  alarms are suppressed.
- **Duration of garage and transport mode**: 60 minutes by default, as in the app.
- **Picture per vehicle**: empty by default. Shown on the map and in cards instead of
  the standard icon. Enter a web address, or the path of a file on your Home Assistant.
  For a file: put it in the folder `www` of the configuration folder and enter
  `/local/` followed by its name, so `www/car.png` becomes `/local/car.png`. If you had
  to create the folder `www`, restart Home Assistant once.

Engine lock, door lock, horn and arming or disarming the protection are deliberately
**not** included.

## Example automation: a theft alert on your phone

The entity name depends on your vehicle. Replace `notify.notify` with the action of
your phone, such as `notify.mobile_app_my_phone`, to choose who gets the message.

```yaml
alias: Car alert
triggers:
  - trigger: state
    entity_id: event.my_car_alert
    not_from: unavailable
conditions:
  - condition: template
    value_template: >
      {{ trigger.to_state.attributes.event_type in
         ['theft_alert', 'unauthorised_movement', 'intrusion'] }}
actions:
  - action: notify.notify
    data:
      message: "Car: {{ trigger.to_state.attributes.event_type }}"
```

## More about the vehicle (Dutch licence plates)

Home Assistant has its own **RDW** integration for vehicles registered in the
Netherlands. It asks for the licence plate and adds the APK expiration date, the date the
vehicle was registered to its current owner, and whether it is insured and has a pending
recall. Add it under **Settings > Devices & services > Add integration > RDW**. It is
separate from this integration and needs nothing from it.

## Privacy and diagnostics

- Your user name and password are stored by Home Assistant in the config entry and are
  sent only to `api.automotive.vodafone.com`.
- For some accounts (the app calls them "smi" accounts) the app sends the user name and
  password with every position request. The integration does the same for those accounts
  only, and stops for good after one refusal.
- **Download diagnostics** contains states and timestamps. It contains no position, plate,
  VIN, contract number or credentials, so it is safe to attach to an issue.
- A picture you set as a web address is loaded by your browser from that address.
  Diagnostics only say how many pictures are set, not where they are.

## Reporting a problem

Open an [issue](https://github.com/jce200/ha-vodafone-automotive/issues) with the
diagnostics file and the log lines of `custom_components.vodafone_automotive`. Never post
your password, plate or position.

## The API in short

Base: `https://api.automotive.vodafone.com/svr/vfa/restservices/v1/`, form data in, JSON
out. Every call needs the fixed `apikey` of the app and, after login, a `sessionId` cookie.
Errors often arrive as HTTP 200 with `{"error": {"code": ...}}`.

| Call | Purpose |
|---|---|
| `POST session/SSO` | Login: SHA-1 of the password plus the password with XXTEA |
| `GET contract/list` | Vehicles and what the subscription allows |
| `GET device/{id}/data` | State, with a date per part |
| `POST device/{id}/properties` | Last known position |
| `GET device/{id}/events/{n}/?type=CONNECTED_CAR` | Alerts |
| `GET device/{id}/trips/summary/v2?from=&to=` | Trips |
| `POST command/family/{name}/send` | Command to the car |
| `POST command/statuses` | Progress of a command |

## Development

```bash
pip install -r requirements_test.txt
pytest
```

The tests run the integration inside Home Assistant against an imitation of the server.
All values in them are invented.

## Trademarks and licence

Vodafone, Vodafone Automotive, Cobra and My Connected Vehicle are trademarks of their
owners and are used here only to say what this integration works with. The Vodafone
logo shown as the integration's icon belongs to Vodafone. It is there only so you can
recognise the service, and it is not covered by the licence below.

Released under the [MIT licence](LICENSE).
