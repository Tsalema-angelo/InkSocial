let bouton = document.querySelector(".dropdown-btn");

let menu = document.querySelector(".dropdown-menu");


bouton.addEventListener("click", function(e){

    e.preventDefault();

    menu.classList.toggle("active");

});