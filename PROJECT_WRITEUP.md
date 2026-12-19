# WarmRoute - Winter Relief Coordination

## 1. Project Overview

WarmRoute is a winter-relief donation and volunteer coordination platform. It connects donation collection points, shelters and volunteers to help distribute essential winter supplies to people who need them.

## 2. Problem Statement

During winter donation drives, blankets, jackets and other essential items are collected at different locations. Shelters may have urgent requirements, but donors, shelters and volunteers often coordinate manually.

This can lead to delays, difficulty identifying urgent needs, unused stock and duplicate allocation of available supplies.

## 3. Proposed Solution

WarmRoute provides a central platform to register donations, record shelter requirements, automatically match available supplies with shelter needs and coordinate volunteer pickups and deliveries.

The matching system prioritises urgency and gives preference to collection points in the same area. It does not invent road distances.

## 4. Main Features

- Donation inventory: Register donated items, quantities and collection locations.
- Shelter requests: Record required items, quantities and urgency levels.
- Smart matching: Match available donations with shelter requirements, prioritising urgent needs.
- Volunteer coordination: Allow volunteers to claim pickup tasks.
- Delivery tracking: Track tasks through Open, Claimed, Picked up and Delivered.
- Stock protection: Use atomic database transactions and stock checks to prevent duplicate claims and over-allocation.
- Impact dashboard: Display available supplies, remaining needs, delivered items and open pickups.

## 5. Technology Stack

Frontend:
- HTML
- CSS
- JavaScript

Local application:
- Python
- SQLite
- Python standard library HTTP server

AWS architecture:
- AWS SAM
- Amazon API Gateway HTTP API
- AWS Lambda with Python 3.13
- Amazon DynamoDB
- Boto3

## 6. Architecture

The working local application uses a Python HTTP server and SQLite database.

The included AWS architecture defines an HTTP API connected to a Python Lambda function, which uses DynamoDB to store donation, shelter and task records. Conditional database transactions are included in the backend to protect stock during volunteer claims.

The AWS template and Lambda code have been built locally. The live AWS deployment and DynamoDB integration have not yet been verified.

## 7. Testing and Verification

The following checks have been completed:

- Tested donation registration.
- Tested shelter registration.
- Tested urgency-based matching.
- Tested volunteer task claiming.
- Tested pickup and delivery status updates.
- Verified that stock and shelter requirements update after delivery.
- Verified dashboard statistics after completed deliveries.
- Automated Python test: 1 test passed.
- JavaScript syntax validation passed.
- AWS SAM template validation passed.
- AWS SAM build succeeded with Boto3 packaged.
- Local Lambda health endpoint returned HTTP 200.

## 8. Expected Impact

WarmRoute aims to make winter-relief coordination more organised and transparent. By connecting available supplies with shelter requirements and volunteers, it can help reduce coordination delays and improve visibility into the delivery process.

The included sample data is illustrative and does not represent real shelter or donor records.

## 9. Future Enhancements

- Deployment using eligible AWS credits or an approved no-cost environment.
- Real-time coordination with verified shelters and donation centres.
- Map-based location support.
- Volunteer authentication and role management.
- Delivery notifications and detailed impact reports.

## 10. AI Assistance Disclosure

AI assistance was used for project planning, architecture guidance, code drafting, debugging and documentation. The project owner ran the local application, reviewed the implementation, performed the available tests and verified the local build. Live AWS deployment and DynamoDB integration remain unverified.

## Repository

https://github.com/pavithrayakkala992/WarmRoute
