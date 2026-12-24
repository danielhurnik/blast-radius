---
id: T10
title: Seller's system never hears that a payout was cancelled
kind_of_change: indirect
split: dev
reporter: support agent, Fenwick
---

## Plain

Passing this on from the people who run the shop system for Kiln & Thistle. They asked us for a payout of 860 € on 4 May, we cancelled it the next day because the bank account was wrong, and their system still shows it as on its way. They get messages from us when a payout is approved, sent, paid or failed, but nothing when we cancel one. They would like to be able to subscribe to that as well. They mentioned that their server moved in April, but the other messages do arrive.

## Developer

`payouts.cancel` does not emit anything. Add a `payout.cancelled` event with the same data as the other payout events, let admins choose it when they add an endpoint, and mention it in the API docs. Existing endpoints do not get it unless they subscribe.
