# PSC-RobotOne

PSC-RobotOne is an open-hardware concept from Hokkaido Open Hardware for filming on the move. Its three-wheeled chassis and camera platform are designed to stabilize footage in two stages. The project is currently documented through concept illustrations. The specifications below are provisional design targets.

## How stabilization works

The lower stage uses active double-wishbone suspension to compensate for bumps and control chassis height and attitude. Above it, a parallel-link platform is designed to correct higher-frequency vibration before it reaches the camera or gimbal. The chassis houses the inertial measurement unit (IMU), control computer, and battery.

![Robot architecture showing the camera platform, chassis, and suspension linkage](Docs/Images/RobotOne_scene.jpg)

## Design targets

| Item | Target |
| --- | --- |
| Camera equipment | Compact camera or gimbal, with a target camera mass of 200–500 g |
| Operating surfaces | Indoor floors and paved roads |
| Control | IMU-based attitude feedback and field-oriented control (FOC) |
| Frame | 3D-printed parts and aluminum components |
| Prototype budget | JPY 50,000–100,000 |

## Planned development

1. Prototype the parallel-link stabilization platform and its controller.
2. Develop the double-wishbone wheel suspension.
3. Integrate both stages and coordinate their control.
4. Add autonomous driving and subject tracking.

## Filming scenarios

The concept illustrates four camera moves: traveling alongside a roller skater, circling a dancer for a 360-degree shot, following a walker or runner from a low angle, and moving between filming positions during an exhibition or product demonstration.

![Four illustrated filming scenarios featuring a skater, dancer, runner, and exhibition presenter](Docs/Images/RobotOne_concept.jpg)

## License

[MIT License](LICENSE)
