---
id: T15
title: Printed statements include the menu and the buttons
kind_of_change: one-file
split: held-out
reporter: finance, Tomáš
---

## Plain

A seller's tax adviser wants the April statement on paper. When I print the page, the menu takes a quarter of every sheet, the bar with my name and the language is at the top, and the buttons and the choice of month are there too. The table is squeezed into what is left and the last column is cut off. I only need the heading, the totals and the table, over the full width.

## Developer

We have no print styles at all. Hide the navigation, the top bar, the inbox, toolbars and buttons for `@media print`, and let the page content use the full width. This is meant for statements, but it can apply to every page.
