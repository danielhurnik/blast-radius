---
id: T03
title: Payouts in dollars are sometimes a cent short
kind_of_change: contract
split: dev
reporter: seller, Odalys
---

## Plain

I sell through your marketplace in euros and have my money paid out in dollars. On 9 April I asked for 130.25 €. Your fee is 0.25, which leaves 130.00, and at the rate you showed me, 1.0825, that is 140.725, so 140.73 dollars. Take off your 0.70 for the conversion and I should have received 140.03, but 140.02 arrived. The same day 250.25 € came to 269.27 instead of 269.28, while 150.25 € was exactly right. It is only a cent, but my accountant asks me about every one of them, and I have never seen a cent too much.

## Developer

`round_minor` uses Python's `round`, which sends an exact half to the even neighbour, so a conversion of 14072.5 becomes 14072 and the seller gets a cent less than anybody would work out by hand. We want halves to go up, everywhere the helper is used: conversion, margin, fees and the average sale. While we are at it, the helper should stop taking floats, because a product like `amount * rate` is not always exactly the half it looks like. It should be handed exact values, so the places that call it have to change what they pass.
